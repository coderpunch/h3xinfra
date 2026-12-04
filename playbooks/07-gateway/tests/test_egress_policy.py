"""Egress policies of the Gateway pods: off by default, then allow lists only."""

import json
import os
from pathlib import Path
import subprocess
import unittest

import yaml


PLAYBOOK = Path(__file__).resolve().parents[1]
CHART = PLAYBOOK / "charts/h3xinfra-gateway-pre"
BASE = {
    "fullnameOverride": "gw-pre",
    "domain": "example.invalid",
    "ipPool": {"ipAddressPools": {"addresses": {"ipv4": "192.0.2.10/32"}}},
}
BACKENDS = [{"namespace": "keycloak", "ports": [8080]}, {"namespace": "mailu", "ports": [443]}]
EXTERNAL = [{"cidrs": ["192.0.2.100/32", "2001:db8::100/128"], "ports": [8123]}]
ISSUER = ["198.51.100.10/32"]


def helm(egress):
    values = dict(BASE, egressPolicy=egress)
    return subprocess.run(
        [os.environ.get("HELM", "helm"), "template", "test", str(CHART), "-n", "gw", "-f", "-"],
        input=json.dumps(values), capture_output=True, text=True, timeout=60,
    )


def policies(egress):
    result = helm(egress)
    if result.returncode:
        raise AssertionError(result.stderr)
    return {doc["metadata"]["name"]: doc["spec"] for doc in yaml.safe_load_all(result.stdout)
            if doc and doc["kind"] == "CiliumNetworkPolicy"}


def tcp(*ports):
    return [{"ports": [{"port": str(port), "protocol": "TCP"} for port in ports]}]


class EgressPolicyTests(unittest.TestCase):
    def test_off_by_default(self):
        self.assertEqual(policies({}), {})

    def test_every_policy_denies_egress_only(self):
        specs = policies({"controller": True, "proxy": True, "backends": BACKENDS})
        self.assertEqual(set(specs), {"gw-pre-controller-egress", "gw-pre-certgen-egress",
                                      "gw-pre-proxy-egress"})
        for spec in specs.values():
            self.assertEqual(spec["enableDefaultDeny"], {"ingress": False, "egress": True})
            self.assertNotIn("ingress", spec)
            text = json.dumps(spec)
            for entity in ("world", "all", "cluster", "host", "remote-node"):
                self.assertNotIn(f'"{entity}"', text)

    def test_controller_reaches_dns_api_and_issuer(self):
        specs = policies({"controller": True, "issuerCIDRs": ISSUER})
        self.assertEqual(set(specs), {"gw-pre-controller-egress", "gw-pre-certgen-egress"})
        controller = specs["gw-pre-controller-egress"]
        self.assertEqual(controller["endpointSelector"], {"matchLabels": {"control-plane": "envoy-gateway"}})
        rules = controller["egress"]
        self.assertIn({"toEntities": ["kube-apiserver"], "toPorts": tcp(6443)}, rules)
        self.assertIn({"toCIDR": ISSUER, "toPorts": tcp(443)}, rules)
        proxy_rule = next(rule for rule in rules if rule.get("toPorts") == tcp(10443))
        self.assertEqual(proxy_rule["toEndpoints"][0]["matchLabels"]["app.kubernetes.io/component"], "proxy")
        certgen = specs["gw-pre-certgen-egress"]
        self.assertEqual(certgen["endpointSelector"], {"matchLabels": {"app": "certgen"}})
        self.assertEqual([r.get("toEntities") for r in certgen["egress"]], [None, ["kube-apiserver"]])

    def test_proxy_reaches_xds_and_listed_backends_only(self):
        spec = policies({"proxy": True, "backends": BACKENDS, "externalBackends": EXTERNAL,
                         "issuerCIDRs": ISSUER})["gw-pre-proxy-egress"]
        self.assertEqual(spec["endpointSelector"]["matchLabels"]["gateway.envoyproxy.io/owning-gateway-name"],
                         "gw-pre-shared")
        rules = spec["egress"]
        self.assertIn({"toEndpoints": [{"matchLabels": {"k8s:io.kubernetes.pod.namespace": "gw",
                                                        "control-plane": "envoy-gateway"}}],
                       "toPorts": tcp(18000)}, rules)
        for backend in BACKENDS:
            self.assertIn({"toEndpoints": [{"matchLabels": {
                "k8s:io.kubernetes.pod.namespace": backend["namespace"]}}],
                "toPorts": tcp(*backend["ports"])}, rules)
        self.assertIn({"toCIDR": EXTERNAL[0]["cidrs"], "toPorts": tcp(8123)}, rules)
        self.assertIn({"toCIDR": ISSUER, "toPorts": tcp(443)}, rules)
        # DNS, xDS, issuer (pods and CIDR), two backends and one external backend.
        self.assertEqual(len(rules), 7)

    def test_proxy_needs_backends(self):
        result = helm({"proxy": True})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("egressPolicy.backends must not be empty", result.stderr)

    def test_playbook_passes_the_inventory_keys_with_off_defaults(self):
        for play in yaml.safe_load((PLAYBOOK / "standup.yml").read_text()):
            for task in play.get("tasks", []):
                if task.get("name") == "Deploy Gateway pre-configuration via Helm":
                    egress = task["kubernetes.core.helm"]["values"]["egressPolicy"]
        self.assertIn("gateway.egress_policy.controller | default(false)", egress["controller"])
        self.assertIn("gateway.egress_policy.proxy | default(false)", egress["proxy"])
        self.assertEqual(set(egress), {"controller", "proxy", "backends", "externalBackends", "issuerCIDRs"})


if __name__ == "__main__":
    unittest.main()
