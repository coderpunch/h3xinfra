"""Check the fixed apt upgrade time of each node without touching hosts.

tasks/unattended-upgrades.yml checks apt_upgrade_time with a plain assert and
writes the drop-in of apt-daily-upgrade.timer. The assert conditions run here
with plain Jinja2 and a stand-in for the Ansible match test.
"""

from pathlib import Path
import re
import shutil
import subprocess
import unittest

import jinja2
import yaml


ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "tasks" / "unattended-upgrades.yml"
INVENTORY = ROOT.parents[1] / "inventory" / "production" / "hosts.yml"
DROPIN = "/etc/systemd/system/apt-daily-upgrade.timer.d/h3x.conf"


def tasks():
    return yaml.safe_load(TASKS.read_text())


def task_with(module, key, value):
    return next(task for task in tasks() if task.get(module, {}).get(key) == value)


def check_passes(**variables):
    """Evaluate the assert conditions in order, as Ansible does."""
    check = next(task for task in tasks() if "ansible.builtin.assert" in task)
    env = jinja2.Environment()
    env.tests["match"] = lambda value, pattern: re.match(pattern, value) is not None
    for condition in check["ansible.builtin.assert"]["that"]:
        if not env.compile_expression(condition)(**variables):
            return False
    return True


def render_dropin(time):
    content = task_with("ansible.builtin.copy", "dest", DROPIN)["ansible.builtin.copy"]["content"]
    return jinja2.Environment(trim_blocks=True).from_string(content).render(apt_upgrade_time=time)


class CheckTests(unittest.TestCase):
    def test_check_is_the_first_task(self):
        self.assertIn("ansible.builtin.assert", tasks()[0])

    def test_valid_times_pass(self):
        for time in ("00:00", "07:00", "07:30", "10:30", "23:59"):
            with self.subTest(time=time):
                self.assertTrue(check_passes(apt_upgrade_time=time))

    def test_invalid_times_fail(self):
        for time in ("7:30", "24:00", "07:60", "07:30 UTC", "07:30:00", "0730", "", " 07:30", None, 630):
            with self.subTest(time=time):
                self.assertFalse(check_passes(apt_upgrade_time=time))

    def test_missing_time_fails(self):
        self.assertFalse(check_passes())

    def test_unquoted_yaml_time_fails(self):
        # YAML 1.1 reads 10:30 without quotes as the number 630 (base 60).
        self.assertEqual(yaml.safe_load("apt_upgrade_time: 10:30"), {"apt_upgrade_time": 630})
        self.assertFalse(check_passes(**yaml.safe_load("apt_upgrade_time: 10:30")))
        self.assertTrue(check_passes(**yaml.safe_load('apt_upgrade_time: "10:30"')))


class DropinTests(unittest.TestCase):
    def test_dropin_sets_a_fixed_time_with_no_random_delay(self):
        lines = render_dropin("08:30").splitlines()
        directives = lines[lines.index("[Timer]") + 1:]
        # The empty OnCalendar= removes the vendor value before the new one.
        self.assertEqual(directives, ["OnCalendar=", "OnCalendar=*-*-* 08:30 UTC", "RandomizedDelaySec=0"])

    def test_dropin_file_and_directory(self):
        copy = task_with("ansible.builtin.copy", "dest", DROPIN)
        self.assertEqual((copy["ansible.builtin.copy"]["owner"], copy["ansible.builtin.copy"]["mode"]), ("root", "0644"))
        directory = task_with("ansible.builtin.file", "path", str(Path(DROPIN).parent))
        self.assertEqual(directory["ansible.builtin.file"]["state"], "directory")
        names = [task["name"] for task in tasks()]
        self.assertLess(names.index(directory["name"]), names.index(copy["name"]))

    def test_daemon_reload_after_a_change(self):
        copy = task_with("ansible.builtin.copy", "dest", DROPIN)
        timers = next(task for task in tasks() if "ansible.builtin.systemd_service" in task)
        self.assertIn("apt-daily-upgrade.timer", timers["loop"])
        self.assertEqual(timers["ansible.builtin.systemd_service"]["daemon_reload"],
                         "{{ %s.changed }}" % copy["register"])
        names = [task["name"] for task in tasks()]
        self.assertLess(names.index(copy["name"]), names.index(timers["name"]))

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze is not installed")
    def test_systemd_accepts_the_calendar(self):
        line = next(line for line in render_dropin("10:30").splitlines() if line.startswith("OnCalendar=*"))
        result = subprocess.run(["systemd-analyze", "calendar", line.split("=", 1)[1]],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Normalized form: *-*-* 10:30:00 UTC", result.stdout)


class ExampleInventoryTests(unittest.TestCase):
    def test_each_node_has_its_own_time_agents_first(self):
        groups = yaml.safe_load(INVENTORY.read_text())["k3s_cluster"]["children"]
        times = {group: {host: values["apt_upgrade_time"] for host, values in groups[group]["hosts"].items()}
                 for group in ("server", "agent")}
        every = {**times["server"], **times["agent"]}
        for host, time in every.items():
            with self.subTest(host=host):
                self.assertTrue(check_passes(apt_upgrade_time=time))
        self.assertEqual(len(set(every.values())), len(every))
        # "HH:MM" strings sort in time order.
        self.assertLess(max(times["agent"].values()), min(times["server"].values()))


if __name__ == "__main__":
    unittest.main()
