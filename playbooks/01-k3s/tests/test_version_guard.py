"""Render the per-node K3s version guard against synthetic probes."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playbook_helpers import LAYER, evaluate, load, render_vars, when_true  # noqa: E402


class InstalledVersionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.play = load(LAYER / "standup.yml")[0]
        cls.binary, cls.lookup, cls.marker, cls.probe, cls.keep, cls.guard = cls.play["tasks"]

    def test_before_other_changes_on_all_nodes(self):
        self.assertEqual(self.play["hosts"], "k3s_cluster")
        self.assertTrue(self.play["become"])
        self.assertTrue(self.play["any_errors_fatal"])
        self.assertFalse(self.play["gather_facts"])
        self.assertEqual(self.binary["ansible.builtin.stat"]["path"], "/usr/local/bin/k3s")
        self.assertEqual(self.probe["ansible.builtin.command"], "/usr/local/bin/k3s --version")
        self.assertFalse(self.probe["changed_when"])
        self.assertFalse(self.probe["check_mode"])

    def test_roles_see_the_same_binary(self):
        self.assertEqual(self.lookup["ansible.builtin.command"], "/usr/bin/which k3s")
        for installed in (True, False):
            for rc, path in ((0, "/usr/local/bin/k3s"), (0, "/usr/bin/k3s"), (1, ""), (2, "")):
                with self.subTest(installed=installed, rc=rc, path=path):
                    failed = evaluate(self.lookup["failed_when"], k3s_binary={"stat": {"exists": installed}},
                                      k3s_lookup={"rc": rc, "stdout": path})
                    expected = (0, "/usr/local/bin/k3s") if installed else (1, "")
                    self.assertEqual(failed, (rc, path) != expected)

    def test_only_a_clean_node_gets_the_inventory_version(self):
        fresh = {"k3s_binary": {"stat": {"exists": False}}}
        self.assertTrue(when_true(self.marker, fresh))
        self.assertIn("/etc/systemd/system/k3s.service", self.marker["loop"])
        self.assertIn("/etc/systemd/system/k3s-agent.service", self.marker["loop"])
        self.assertIn("/etc/rancher/k3s/k3s-ansible-restart.state", self.marker["loop"])
        for exists in (True, False):
            self.assertIs(evaluate(self.marker["failed_when"], k3s_marker={"stat": {"exists": exists}}), exists)
        for task in (self.probe, self.keep, self.guard):
            self.assertFalse(when_true(task, fresh))
            self.assertTrue(when_true(task, {"k3s_binary": {"stat": {"exists": True}}}))

    def test_installed_version_per_host_overrides_the_floor(self):
        for version in ("v1.37.4+k3s1", "v1.37.6+k3s2", "v1.36.12+k3s1"):
            with self.subTest(version=version):
                data = {"rc": 0, "stdout_lines": [f"k3s version {version} (abcdef)", "go version go1.25"]}
                self.assertFalse(evaluate(self.probe["failed_when"], k3s_installed=data))
                context = render_vars(self.keep["ansible.builtin.set_fact"],
                                      {"k3s_version": "v1.37.5+k3s1", "k3s_installed": data})
                self.assertEqual(context["k3s_version"], version)
                overrides = [{"skip_download": value} for value in ("true", "yes", "false", True, False)]
                for extra in ({}, {"k3s_version": "v1.38.0+k3s1"}, {"airgap_dir": "/tmp"}, *overrides):
                    rules = self.guard["ansible.builtin.assert"]["that"]
                    self.assertEqual(all(evaluate(rule, **(context | extra)) for rule in rules), not extra)

    def test_missing_or_invalid_version_stops_the_run(self):
        for rc, lines in ((1, ["k3s version v1.37.4+k3s1"]), (127, []), (0, []), (0, ["unknown"]),
                          (0, ["k3s version v1.37.4"]), (0, ["k3s version v1.37.4+k3s1-other"])):
            with self.subTest(rc=rc, lines=lines):
                self.assertTrue(evaluate(self.probe["failed_when"], k3s_installed={"rc": rc, "stdout_lines": lines}))


if __name__ == "__main__":
    unittest.main()
