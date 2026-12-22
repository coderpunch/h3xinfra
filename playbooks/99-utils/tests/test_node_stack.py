"""Check the public stack without a connection to a cluster."""
from pathlib import Path
import unittest

import yaml


PLAYBOOKS = Path(__file__).resolve().parents[2]


class NodeStack(unittest.TestCase):
    def test_node_install_and_status_in_order(self):
        plays = yaml.safe_load((PLAYBOOKS / "stack-standup.yml").read_text())
        expected = ["00-prep/standup.yml", "01-k3s/standup.yml",
                    "99-utils/kube-connect.yml", "99-utils/cluster-status.yml"]
        self.assertEqual(plays, [{"import_playbook": path} for path in expected])
        for path in expected:
            self.assertTrue((PLAYBOOKS / path).is_file(), path)

    def test_reset_requires_confirmation_before_any_action(self):
        plays = yaml.safe_load((PLAYBOOKS / "stack-teardown.yml").read_text())
        self.assertEqual([play.get("import_playbook") for play in plays],
                         ["99-utils/confirm-destroy.yml", "01-k3s/teardown.yml", None])
        self.assertNotIn("when", plays[0])
        self.assertEqual(plays[-1]["serial"], 1)
        reboot, = (task for task in plays[-1]["tasks"] if "ansible.builtin.reboot" in task)
        self.assertEqual(reboot["when"], "k3s_was_removed_on_node | default(false)")

    def test_realm_and_cluster_dns_have_separate_entry_points(self):
        for path in ("01-k3s/coredns.yml", "10-keycloak/realm.yml"):
            self.assertTrue((PLAYBOOKS / path).is_file(), path)
        self.assertEqual(sorted(p.parent.name for p in PLAYBOOKS.glob("*/standup.yml")),
                         ["00-prep", "01-k3s"])


if __name__ == "__main__":
    unittest.main()
