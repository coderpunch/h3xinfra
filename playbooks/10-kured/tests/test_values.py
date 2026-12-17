"""Render the kured Helm values of the standup playbook without hosts or a cluster."""

from pathlib import Path
import unittest

import jinja2
from jinja2.nativetypes import NativeEnvironment
import yaml


LAYER = Path(__file__).resolve().parents[1]
INVENTORY = LAYER.parents[1] / "inventory/production/host_vars/k8s/kured.yml"
ALERTS = ("^(LonghornRebuildInProgress|LonghornVolumeFaulted|LonghornMetricsAbsent|KubeNodeNotReady"
          "|KubeNodeNotReadyCordoned|KubeNodeUnreachable|GitOpsRolloutInProgress|NodeUpgradeInProgress)$")
# The reboot window starts after the night deploys; Tuesday is the K3s upgrade day.
WINDOW = {
    "startTime": "08:00",
    "endTime": "12:00",
    "timeZone": "UTC",
    "rebootDays": ["mo", "we", "th", "fr", "sa", "su"],
    "lockTtl": "45m",
    "lockReleaseDelay": "20m",
}


def configuration(kured):
    """Return the rendered `configuration` values of the kured Helm task."""
    plays = yaml.safe_load((LAYER / "standup.yml").read_text())
    task = next(task for play in plays for task in play.get("tasks", [])
                if "kubernetes.core.helm" in task)
    env = NativeEnvironment(undefined=jinja2.ChainableUndefined)
    return {key: env.from_string(value).render(kured=kured) if isinstance(value, str) else value
            for key, value in task["kubernetes.core.helm"]["values"]["configuration"].items()}


class KuredValuesTests(unittest.TestCase):
    def test_playbook_defaults_set_the_reboot_window_and_lock_times(self):
        values = configuration({"namespace": "kured", "release_name_prefix": "h3xinfra-kured"})
        self.assertEqual({key: values[key] for key in WINDOW}, WINDOW)

    def test_example_inventory_keeps_the_same_values_and_the_alert_gate(self):
        values = configuration(yaml.safe_load(INVENTORY.read_text())["kured"])
        self.assertEqual({key: values[key] for key in WINDOW}, WINDOW)
        self.assertEqual(values["alertFilterRegexp"], ALERTS)

    def test_only_firing_alerts_that_match_the_filter_block_a_reboot(self):
        values = configuration({})
        self.assertIs(values["alertFilterMatchOnly"], True)
        self.assertIs(values["alertFiringOnly"], True)


if __name__ == "__main__":
    unittest.main()
