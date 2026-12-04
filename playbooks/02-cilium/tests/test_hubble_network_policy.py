"""Only the Hubble UI and Prometheus may reach Hubble Relay; no pod may reach the UI."""

import json
import os
from pathlib import Path
import subprocess
import unittest

import yaml


LAYER = Path(__file__).resolve().parents[1]
CHART = LAYER / "charts/h3xinfra-cilium-post"


def policies(values):
    result = subprocess.run(
        [os.environ.get("HELM", "helm"), "template", "h3xinfra-cilium-post", str(CHART),
         "-n", "kube-system", "-f", "-"],
        input=json.dumps(values), capture_output=True, text=True, check=True, timeout=30,
    )
    return {doc["spec"]["podSelector"]["matchLabels"]["k8s-app"]: doc
            for doc in yaml.safe_load_all(result.stdout)
            if isinstance(doc, dict) and doc.get("kind") == "NetworkPolicy"}


class HubbleNetworkPolicyTests(unittest.TestCase):
    def test_relay_admits_only_the_ui_and_prometheus(self):
        relay = policies({})["hubble-relay"]
        self.assertEqual(relay["metadata"]["namespace"], "kube-system")
        self.assertEqual(relay["spec"], {
            "podSelector": {"matchLabels": {"k8s-app": "hubble-relay"}},
            "policyTypes": ["Ingress"],
            "ingress": [
                {"from": [{"podSelector": {"matchLabels": {"k8s-app": "hubble-ui"}}}],
                 "ports": [{"protocol": "TCP", "port": 4245}]},
                {"from": [{
                    "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "monitoring"}},
                    "podSelector": {"matchLabels": {"app.kubernetes.io/name": "prometheus"}},
                }],
                 "ports": [{"protocol": "TCP", "port": 9966}]},
            ],
        })

    def test_ui_admits_no_pod(self):
        ui = policies({})["hubble-ui"]
        self.assertEqual(ui["spec"], {
            "podSelector": {"matchLabels": {"k8s-app": "hubble-ui"}},
            "policyTypes": ["Ingress"],
        })

    def test_policies_select_only_the_hubble_pods(self):
        # A policy with an empty podSelector would deny all of kube-system.
        self.assertEqual(set(policies({})), {"hubble-relay", "hubble-ui"})

    def test_switch_removes_both_policies(self):
        self.assertEqual(policies({"hubbleNetworkPolicy": {"enabled": False}}), {})

    def test_standup_passes_the_inventory_switch(self):
        plays = yaml.safe_load((LAYER / "standup.yml").read_text())
        tasks = [task for play in plays for task in play.get("tasks", [])]
        post = next(task for task in tasks
                    if task.get("name") == "Deploy Cilium host firewall and Hubble policies via Helm")
        self.assertEqual(post["kubernetes.core.helm"]["values"]["hubbleNetworkPolicy"], {
            "enabled": "{{ cilium.hubble_network_policy.enabled | default(true) | bool }}"})


if __name__ == "__main__":
    unittest.main()
