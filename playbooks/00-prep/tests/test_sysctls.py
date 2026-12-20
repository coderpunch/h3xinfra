"""Static checks for the host sysctls that 00-prep sets."""

from pathlib import Path
import re
import unittest

from jinja2 import Environment, Template
import yaml


PREP = Path(__file__).resolve().parents[1]
PLAYBOOKS = PREP.parent
# A src_valid_mark entry set to 1: `name: ..., value: "1"`, `...=1` or `...: 1`.
SETS_ONE = re.compile(r"src_valid_mark\b[\"']?\s*(?:,\s*value)?\s*[:=]\s*[\"']?1\b")


def sysctl_items(playbook):
    """Yield (name, value) for every ansible.posix.sysctl entry of a playbook."""
    for play in playbook:
        for task in play.get("tasks", []) + play.get("pre_tasks", []) + play.get("post_tasks", []):
            for step in [task] + task.get("block", []):
                module = step.get("ansible.posix.sysctl") or step.get("sysctl")
                if not module:
                    continue
                for item in step.get("loop", [None]):
                    name = item["name"] if item and module["name"] == "{{ item.name }}" else module["name"]
                    value = item["value"] if item and module["value"] == "{{ item.value }}" else module["value"]
                    yield name, str(value)


class SrcValidMarkTests(unittest.TestCase):
    """src_valid_mark=1 on the host breaks Cilium's IPv4 transparent DNS proxy.

    The reverse-path check then uses the TPROXY mark 0x200, finds the local
    route of Cilium's policy routing table for the pod address and drops the
    redirected DNS query as a martian source. WireGuard pods set the sysctl in
    their own network namespace (pod securityContext.sysctls, allowed by
    kubelet_allowed_unsafe_sysctls in 01-k3s).
    """

    def test_prep_resets_src_valid_mark_to_zero(self):
        items = [(n, v) for n, v in sysctl_items(yaml.safe_load((PREP / "standup.yml").read_text()))
                 if n.endswith(".src_valid_mark")]
        # Set explicitly, so a node that still has 1 is reset live and in
        # /etc/sysctl.conf.
        self.assertEqual(items, [("net.ipv4.conf.all.src_valid_mark", "0")])

    def test_no_playbook_sets_src_valid_mark_to_one_on_a_host(self):
        for path in sorted(PLAYBOOKS.rglob("*.yml")) + sorted(PLAYBOOKS.rglob("*.yaml")):
            if "/charts/" in str(path) or "/tests/" in str(path):
                continue
            # Comments may explain the setting; only YAML content counts.
            content = "\n".join(line.split("#", 1)[0] for line in path.read_text().splitlines())
            with self.subTest(path=str(path.relative_to(PLAYBOOKS))):
                self.assertIsNone(SETS_ONE.search(content))

    def test_pattern_catches_the_old_setting(self):
        for text in ('- { name: net.ipv4.conf.all.src_valid_mark, value: "1" }',
                     "sysctl -w net.ipv4.conf.all.src_valid_mark=1",
                     "net.ipv4.conf.all.src_valid_mark: 1"):
            with self.subTest(text=text):
                self.assertIsNotNone(SETS_ONE.search(text))
        self.assertIsNone(SETS_ONE.search('- { name: net.ipv4.conf.all.src_valid_mark, value: "0" }'))


class KernelHardeningTests(unittest.TestCase):
    """Defense-in-depth sysctls (security analysis SA-42)."""

    def setUp(self):
        self.playbook = yaml.safe_load((PREP / "standup.yml").read_text())
        self.items = dict(sysctl_items(self.playbook))

    def test_values(self):
        self.assertEqual(self.items["kernel.sysrq"], "176")
        self.assertEqual(self.items["kernel.unprivileged_bpf_disabled"], "1")
        # 2 also blinds the Cilium programs; a blinded program can fail to JIT,
        # and with CONFIG_BPF_JIT_ALWAYS_ON it then does not load.
        self.assertEqual(self.items["net.core.bpf_jit_harden"], "1")
        self.assertEqual(self.items["kernel.kexec_load_disabled"], "1")

    def test_kexec_stays_open_where_kdump_is_enabled(self):
        # kdump-tools.service loads the crash kernel through kexec after
        # systemd-sysctl at boot.
        tasks = self.playbook[0]["tasks"]
        names = [task["name"] for task in tasks]
        check = tasks[names.index("Check if kdump runs at boot")]
        self.assertEqual(check["ansible.builtin.command"], "systemctl is-enabled kdump-tools.service")
        self.assertFalse(check["changed_when"])
        self.assertFalse(check["failed_when"])
        self.assertFalse(check["check_mode"])
        block = tasks[names.index("Block kexec where kdump does not use it")]
        state = Template(block["ansible.posix.sysctl"]["state"])
        result = check["register"]
        # systemctl is-enabled: 0 for enabled, 1 for disabled, 4 for no such unit.
        self.assertEqual(state.render({result: {"rc": 0}}), "absent")
        for rc in (1, 4):
            self.assertEqual(state.render({result: {"rc": rc}}), "present")


class ReservedLocalPortsTests(unittest.TestCase):
    """net.ipv4.ip_local_reserved_ports comes from the inventory.

    The bad source ports are a property of the internet gateway of a site.
    Without the variable, 00-prep does not touch the sysctl.
    """

    def setUp(self):
        tasks = yaml.safe_load((PREP / "standup.yml").read_text())[0]["tasks"]
        self.task = next(task for task in tasks if task["name"] == "Reserve local ports")

    def test_task_sets_the_inventory_value(self):
        self.assertEqual(self.task["ansible.posix.sysctl"], {
            "name": "net.ipv4.ip_local_reserved_ports", "value": "{{ ip_local_reserved_ports }}",
            "state": "present", "sysctl_set": True, "reload": True})
        items = [name for name, _ in sysctl_items(yaml.safe_load((PREP / "standup.yml").read_text()))]
        self.assertEqual(items.count("net.ipv4.ip_local_reserved_ports"), 1)
        self.assertNotIn("net.ipv4.ip_local_port_range", items)

    def test_task_runs_only_with_a_value(self):
        when = Environment().compile_expression(self.task["when"])
        self.assertFalse(when())
        self.assertFalse(when(ip_local_reserved_ports=None))
        self.assertFalse(when(ip_local_reserved_ports=""))
        self.assertTrue(when(ip_local_reserved_ports=49152))
        self.assertTrue(when(ip_local_reserved_ports="49152,51001-51020"))

    def test_tag_selects_only_this_task(self):
        # --tags reserved-ports must run nothing else of 00-prep. Thus no
        # other task of the play, or of the task files that it imports, has
        # a tag (an "always" tag would also run).
        self.assertEqual(self.task["tags"], ["reserved-ports"])
        play = yaml.safe_load((PREP / "standup.yml").read_text())[0]
        self.assertNotIn("tags", play)
        tasks = list(play["tasks"])
        for task in play["tasks"]:
            if "ansible.builtin.import_tasks" in task:
                tasks += yaml.safe_load((PREP / task["ansible.builtin.import_tasks"]).read_text())
        tagged = [task["name"] for task in tasks for step in [task] + task.get("block", []) if "tags" in step]
        self.assertEqual(tagged, ["Reserve local ports"])

    def test_example_inventory_does_not_set_it(self):
        inventory = PLAYBOOKS.parent / "inventory/production/group_vars/k3s_cluster/main.yml"
        self.assertNotIn("ip_local_reserved_ports", yaml.safe_load(inventory.read_text()))


if __name__ == "__main__":
    unittest.main()
