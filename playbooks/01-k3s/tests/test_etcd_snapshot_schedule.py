"""Check the etcd snapshot schedule of the example inventory.

The k3s_server role merges server_config_yaml into /etc/rancher/k3s/config.yaml.
K3s takes the scheduled etcd snapshots at the times of
etcd-snapshot-schedule-cron, in the time zone of the node (UTC). The snapshot
at 04:30 is the restore point before the deploy hours (05:00-07:00 UTC).
No hosts are contacted.
"""

from pathlib import Path
import sys
import unittest

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playbook_helpers import LAYER, environment, load  # noqa: E402


GROUP_VARS = LAYER.parents[1] / "inventory" / "production" / "group_vars" / "k3s_cluster" / "main.yml"
README = LAYER / "README.md"
SCHEDULE = "30 4,16 * * *"


def server_config():
    template = load(GROUP_VARS)["server_config_yaml"]
    # k3s_agent_token is not set: the agent-token line renders empty.
    rendered = environment(native=False).from_string(template).render()
    return yaml.safe_load(rendered)


class ScheduleTests(unittest.TestCase):
    def test_snapshots_at_04_30_and_16_30(self):
        self.assertEqual(server_config()["etcd-snapshot-schedule-cron"], SCHEDULE)

    def test_readme_examples_use_names_that_the_off_node_copy_takes(self):
        # The off-node copy takes only etcd-snapshot-* and on-demand-* files.
        for line in README.read_text().splitlines():
            if "etcd-snapshot save --name" in line:
                with self.subTest(line=line.strip()):
                    name = line.split("--name", 1)[1].split()[0]
                    self.assertTrue(name.startswith("on-demand-"), name)


if __name__ == "__main__":
    unittest.main()
