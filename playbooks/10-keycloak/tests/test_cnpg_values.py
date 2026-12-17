"""Check the reviewed values file of the shared CloudNativePG operator."""

from pathlib import Path
import unittest

import yaml


VALUES = Path(__file__).resolve().parents[1] / "cnpg-values.yaml"


class CnpgValuesTests(unittest.TestCase):
    def test_database_clusters_restart_five_minutes_apart(self):
        data = yaml.safe_load(VALUES.read_text())["config"]["data"]
        # ConfigMap data must be a string. The chart writes it to the
        # ConfigMap cnpg-controller-manager-config.
        self.assertEqual(data, {"CLUSTERS_ROLLOUT_DELAY": "300"})


if __name__ == "__main__":
    unittest.main()
