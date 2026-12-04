"""Only node identities may reach iSCSI (TCP 3260) on the instance-manager pods."""

import json
import os
from pathlib import Path
import subprocess
import unittest

import yaml


CHART = Path(__file__).resolve().parents[1] / "charts/h3xinfra-longhorn-post"
PORT_3260 = [{"ports": [{"port": "3260", "protocol": "TCP"}]}]


def iscsi_policies(values):
    result = subprocess.run(
        [os.environ.get("HELM", "helm"), "template", "test-longhorn", str(CHART),
         "-n", "longhorn-system", "-f", "-"],
        input=json.dumps(values), capture_output=True, text=True, check=True, timeout=30,
    )
    return [doc for doc in yaml.safe_load_all(result.stdout)
            if isinstance(doc, dict) and doc.get("kind") == "CiliumNetworkPolicy"]


class IscsiDenyPolicyTests(unittest.TestCase):
    def test_denies_3260_from_pods_and_world_only(self):
        policies = iscsi_policies({})
        self.assertEqual(len(policies), 1)
        policy = policies[0]
        self.assertEqual(policy["metadata"]["namespace"], "longhorn-system")
        spec = policy["spec"]
        self.assertEqual(spec["endpointSelector"], {"matchLabels": {"longhorn.io/component": "instance-manager"}})
        # The policy must not switch the pods to default deny.
        self.assertEqual(spec["enableDefaultDeny"], {"ingress": False, "egress": False})
        self.assertNotIn("ingress", spec)
        self.assertNotIn("egress", spec)
        self.assertEqual(spec["ingressDeny"], [
            {"fromEndpoints": [{"matchExpressions": [
                {"key": "k8s:io.kubernetes.pod.namespace", "operator": "Exists"}]}],
             "toPorts": PORT_3260},
            {"fromEntities": ["world"], "toPorts": PORT_3260},
        ])
        # The initiator connects from the node: node identities stay allowed.
        text = json.dumps(spec)
        for entity in ("host", "remote-node", "cluster", "all"):
            self.assertNotIn(f'"{entity}"', text)

    def test_can_turn_off(self):
        self.assertEqual(iscsi_policies({"iscsiDenyPolicy": {"enabled": False}}), [])


if __name__ == "__main__":
    unittest.main()
