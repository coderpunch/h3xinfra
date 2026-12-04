"""The Longhorn UI pods get no ServiceAccount token."""

from pathlib import Path
import unittest

import yaml


PLAYBOOK = Path(__file__).resolve().parents[1] / "standup.yml"
TASK = "Remove the ServiceAccount token from the Longhorn UI pods"


def tasks():
    return [task for play in yaml.safe_load(PLAYBOOK.read_text())
            for task in play.get("tasks", [])]


class UiTokenTests(unittest.TestCase):
    def test_playbook_turns_off_the_token_of_the_ui_pods(self):
        task = next(task for task in tasks() if task.get("name") == TASK)
        module = task["kubernetes.core.k8s"]
        self.assertEqual(module["state"], "patched")
        definition = module["definition"]
        self.assertEqual((definition["kind"], definition["metadata"]["name"]),
                         ("Deployment", "longhorn-ui"))
        self.assertEqual(definition["spec"], {
            "template": {"spec": {"automountServiceAccountToken": False}},
        })

    def test_patch_runs_after_the_helm_release(self):
        names = [task.get("name") for task in tasks()]
        self.assertGreater(names.index(TASK), names.index("Deploy Longhorn via Helm"))


if __name__ == "__main__":
    unittest.main()
