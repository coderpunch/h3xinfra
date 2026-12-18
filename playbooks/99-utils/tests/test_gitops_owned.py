"""Check the gitops_owned lines of stack-standup.yml and their documentation.

Parses the files only. No Ansible playbook and no cluster command runs.
"""
from pathlib import Path
import re
import unittest

import jinja2
import yaml

PLAYBOOKS = Path(__file__).resolve().parents[2]
ROOT = PLAYBOOKS.parent
STACK = yaml.safe_load((PLAYBOOKS / "stack-standup.yml").read_text())
# The node layers, the K3s CoreDNS settings and the utilities stay with
# Ansible. They have no gitops_owned line.
ANSIBLE_ONLY = ["00-prep/standup.yml", "01-k3s/standup.yml", "01-k3s/coredns.yml",
                "99-utils/cluster-status.yml"]
# Layers with a name that the public stack does not import.
NOT_IN_STACK = {"keycloak": "10-keycloak", "argocd": "10-argocd"}


def line(name):
    return f"'{name}' not in (gitops_owned | default([]))"


def layer(path):
    return path.split("/")[0]


def name(path):
    """The directory name without the number: 10-intel-gpu/standup.yml -> intel-gpu."""
    return layer(path).split("-", 1)[1]


def conditions(play):
    when = play.get("when", [])
    return [when] if isinstance(when, str) else when


class GitopsOwned(unittest.TestCase):
    def test_each_component_import_has_one_line_with_its_name(self):
        for play in STACK:
            path = play["import_playbook"]
            with self.subTest(path=path):
                if path in ANSIBLE_ONLY:
                    self.assertEqual(conditions(play), [])
                else:
                    self.assertEqual(path, f"{layer(path)}/standup.yml")
                    self.assertEqual([c for c in conditions(play) if "gitops_owned" in c], [line(name(path))])

    def test_ansible_only_parts_are_in_the_stack(self):
        imports = [play["import_playbook"] for play in STACK]
        for path in ANSIBLE_ONLY:
            self.assertIn(path, imports)

    def test_stack_connects_to_the_cluster_when_each_layer_is_skipped(self):
        # A gitops_owned line also skips the kube-connect play of its layer.
        # cluster-status.yml runs kubectl, thus one import with no line must
        # connect to the cluster before it.
        coredns = yaml.safe_load((PLAYBOOKS / "01-k3s/coredns.yml").read_text())
        self.assertIn("../99-utils/kube-connect.yml", [play.get("import_playbook") for play in coredns])
        imports = [play["import_playbook"] for play in STACK]
        self.assertLess(imports.index("01-k3s/coredns.yml"), imports.index("99-utils/cluster-status.yml"))

    def test_default_is_that_ansible_deploys_each_component(self):
        runs = jinja2.Environment(undefined=jinja2.ChainableUndefined).compile_expression(line("kured"))
        # Not set: also the kube-connect play on localhost runs.
        self.assertTrue(runs())
        self.assertTrue(runs(gitops_owned=[]))
        self.assertTrue(runs(gitops_owned=["cilium"]))
        self.assertFalse(runs(gitops_owned=["cilium", "kured"]))
        example = yaml.safe_load((ROOT / "inventory/production/group_vars/all/main.yml").read_text())
        self.assertNotIn("gitops_owned", example)

    def test_inventory_guide_lists_each_name(self):
        guide = (ROOT / "inventory/README.md").read_text()
        table = dict(re.findall(r"(?m)^\| `([a-z-]+)` \| `playbooks/([0-9a-z-]+)/standup\.yml` \|$", guide))
        expected = {name(play["import_playbook"]): layer(play["import_playbook"])
                    for play in STACK if play["import_playbook"] not in ANSIBLE_ONLY}
        self.assertEqual(table, {**expected, **NOT_IN_STACK})
        for directory in table.values():
            self.assertTrue((PLAYBOOKS / directory / "standup.yml").is_file(), directory)


if __name__ == "__main__":
    unittest.main()
