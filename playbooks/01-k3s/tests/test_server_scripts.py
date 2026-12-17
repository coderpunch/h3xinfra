"""Static checks and stub runs of h3x-freeze, h3x-unfreeze and h3x-sync.

Stub k3s, id and logger commands replace the system tools. The stub k3s
records each kubectl call and answers from environment variables. No cluster
or node is contacted, and nothing goes to the journal.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parent))
from playbook_helpers import LAYER, load  # noqa: E402


SCRIPTS = ["h3x-freeze", "h3x-unfreeze", "h3x-sync"]
LOCK_KEY = "weave.works/kured-node-lock"
MANUAL = '{"nodeID":"manual"}'
NODE_LOCK = '{"nodeID":"h3xsrv02","metadata":{"unschedulable":false},"created":"2026-12-17T08:10:00Z","TTL":2700000000000}'
CONTROLLER = ["-n", "argocd", "scale", "statefulset", "h3xinfra-argocd-main-application-controller"]
UPGRADER = ["-n", "system-upgrade", "scale", "deployment", "system-upgrade-controller"]

# The stub answers each kubectl call: STUB_<KEY>_OUT is the output and
# STUB_<KEY>_RC the exit code (default 0).
K3S_STUB = """#!{python}
import json, os, sys
args = sys.argv[1:]
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps(["k3s"] + args) + "\\n")
key = "OTHER"
if "scale" in args:
    key = "SCALE_" + args[args.index("scale") + 1].upper()
elif "annotate" in args:
    key = "ANNOTATE"
elif "patch" in args:
    key = "PATCH"
elif "nodes" in args:
    key = "NODES"
elif "jobs" in args:
    key = "JOBS"
elif "ds" in args:
    key = "LOCK"
elif "application" in args:
    key = "OPERATION" if "jsonpath={{.operation}}" in args else "OPTIONS"
sys.stdout.write(os.environ.get("STUB_" + key + "_OUT", ""))
sys.exit(int(os.environ.get("STUB_" + key + "_RC", "0")))
"""


class InstallTests(unittest.TestCase):
    def test_play_installs_the_scripts_on_the_servers_only(self):
        play = load(LAYER / "server-scripts.yml")[0]
        self.assertEqual(play["hosts"], "server")
        self.assertIs(play["become"], True)
        task = play["tasks"][0]
        copy = task["ansible.builtin.copy"]
        self.assertEqual(task["loop"], SCRIPTS)
        self.assertEqual(copy["src"], "files/{{ item }}")
        self.assertEqual(copy["dest"], "/usr/local/sbin/{{ item }}")
        self.assertEqual((copy["owner"], copy["group"], copy["mode"]), ("root", "root", "0755"))

    def test_standup_imports_the_play(self):
        imports = [p.get("import_playbook") for p in load(LAYER / "standup.yml")]
        self.assertIn("server-scripts.yml", imports)

    def test_scripts_are_posix_sh_with_set_u_and_no_set_e(self):
        for name in SCRIPTS:
            with self.subTest(script=name):
                lines = (LAYER / "files" / name).read_text().splitlines()
                self.assertEqual(lines[0], "#!/bin/sh")
                self.assertIn("set -u", lines)
                self.assertFalse([line for line in lines if line.strip().startswith("set -e")])

    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck is not installed")
    def test_shellcheck(self):
        result = subprocess.run(["shellcheck", "-s", "sh"] + [str(LAYER / "files" / n) for n in SCRIPTS],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout)


class ScriptRun(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.log = self.tmp / "calls.jsonl"
        self.stub("k3s", K3S_STUB.format(python=sys.executable))
        self.stub("id", '#!/bin/sh\n[ "$1" = -u ] && echo "${STUB_UID:-0}"\n')
        self.stub("logger", '#!/bin/sh\nprintf "%s\\n" "$*" >> "$STUB_LOGGER"\n')

    def stub(self, name, body):
        path = self.bin / name
        path.write_text(body)
        path.chmod(0o755)

    def run_script(self, name, *args, **answers):
        # Keep the environment of the test run: the stub k3s runs this
        # Python, and a Python from actions/setup-python needs LD_LIBRARY_PATH.
        env = {key: value for key, value in os.environ.items() if not key.startswith("STUB_")}
        env.update({"PATH": f"{self.bin}:{os.environ['PATH']}", "STUB_LOG": str(self.log),
                    "STUB_LOGGER": str(self.tmp / "journal"), "SUDO_USER": "ansible"})
        env.update({f"STUB_{key}": str(value) for key, value in answers.items()})
        return subprocess.run(["sh", str(LAYER / "files" / name), *args], env=env,
                              capture_output=True, text=True, timeout=30)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line)[2:] for line in self.log.read_text().splitlines()]

    def journal(self):
        return (self.tmp / "journal").read_text()


class FreezeTests(ScriptRun):
    def test_freeze_stops_both_controllers_and_locks_kured(self):
        result = self.run_script("h3x-freeze", "bad Envoy release", NODES_OUT="")
        self.assertEqual(result.returncode, 0, result.stdout)
        calls = self.calls()
        self.assertIn(CONTROLLER + ["--replicas=0"], calls)
        self.assertIn(UPGRADER + ["--replicas=0"], calls)
        # No --overwrite: if kured takes the lock first, the annotate fails.
        self.assertIn(["-n", "kured", "annotate", "ds", "h3xinfra-kured-main", f"{LOCK_KEY}={MANUAL}"], calls)
        self.assertIn(["-n", "system-upgrade", "get", "jobs", "--no-headers"], calls)
        self.assertIn(["get", "nodes", "--no-headers"], calls)
        self.assertIn("freeze by ansible: bad Envoy release", self.journal())

    def test_freeze_keeps_the_lock_of_a_node(self):
        result = self.run_script("h3x-freeze", "x", LOCK_OUT=NODE_LOCK)
        self.assertEqual(result.returncode, 1)
        self.assertFalse([c for c in self.calls() if "annotate" in c])
        self.assertIn("a reboot is in work", result.stdout)

    def test_freeze_again_keeps_the_manual_lock(self):
        result = self.run_script("h3x-freeze", "x", LOCK_OUT=MANUAL)
        self.assertEqual(result.returncode, 0)
        self.assertFalse([c for c in self.calls() if "annotate" in c])
        self.assertIn("already locked", result.stdout)

    def test_each_step_runs_after_a_failed_step(self):
        result = self.run_script("h3x-freeze", "x", SCALE_STATEFULSET_RC=1, SCALE_DEPLOYMENT_RC=1, LOCK_RC=1)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.count("ERROR:"), 3)
        calls = self.calls()
        self.assertIn(UPGRADER + ["--replicas=0"], calls)
        self.assertFalse([c for c in calls if "annotate" in c])
        self.assertIn(["get", "nodes", "--no-headers"], calls)

    def test_freeze_prints_the_cordoned_nodes(self):
        nodes = "h3xpi04   Ready                      <none>   200d   v1.37.3+k3s1\n" \
                "h3xsrv02  Ready,SchedulingDisabled   <none>   200d   v1.37.3+k3s1\n"
        result = self.run_script("h3x-freeze", "x", NODES_OUT=nodes)
        self.assertIn("h3xsrv02  Ready,SchedulingDisabled", result.stdout)
        self.assertNotIn("h3xpi04", result.stdout)

    def test_freeze_reports_nodes_it_cannot_read(self):
        result = self.run_script("h3x-freeze", "x", NODES_RC=1)
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR: the nodes are not read", result.stdout)
        self.assertNotIn("none", result.stdout.split("Cordoned nodes:")[1])

    def test_root_only(self):
        for name in SCRIPTS:
            with self.subTest(script=name):
                args = ("app",) if name == "h3x-sync" else ()
                result = self.run_script(name, *args, UID=1000)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(self.calls(), [])


class UnfreezeTests(ScriptRun):
    def test_unfreeze_starts_both_controllers_and_removes_the_manual_lock(self):
        result = self.run_script("h3x-unfreeze", LOCK_OUT=MANUAL)
        self.assertEqual(result.returncode, 0, result.stdout)
        calls = self.calls()
        self.assertIn(CONTROLLER + ["--replicas=1"], calls)
        self.assertIn(UPGRADER + ["--replicas=1"], calls)
        self.assertIn(["-n", "kured", "annotate", "ds", "h3xinfra-kured-main", f"{LOCK_KEY}-"], calls)
        self.assertIn(["get", "nodes", "--no-headers"], calls)

    def test_unfreeze_keeps_the_lock_of_a_node(self):
        result = self.run_script("h3x-unfreeze", LOCK_OUT=NODE_LOCK)
        self.assertEqual(result.returncode, 0)
        self.assertFalse([c for c in self.calls() if "annotate" in c])
        self.assertIn("the lock stays", result.stdout)

    def test_unfreeze_with_no_lock(self):
        result = self.run_script("h3x-unfreeze")
        self.assertEqual(result.returncode, 0)
        self.assertFalse([c for c in self.calls() if "annotate" in c])

    def test_unfreeze_reports_nodes_it_cannot_read(self):
        result = self.run_script("h3x-unfreeze", LOCK_OUT=MANUAL, NODES_RC=1)
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR: the nodes are not read", result.stdout)
        self.assertNotIn("none", result.stdout.split("Cordoned nodes:")[1])

    def test_unfreeze_does_not_remove_a_lock_that_it_cannot_read(self):
        result = self.run_script("h3x-unfreeze", LOCK_RC=1, SCALE_STATEFULSET_RC=1)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.count("ERROR:"), 2)
        self.assertFalse([c for c in self.calls() if "annotate" in c])
        self.assertIn(UPGRADER + ["--replicas=1"], self.calls())


class SyncTests(ScriptRun):
    def patch_body(self):
        patch = next(c for c in self.calls() if "patch" in c)
        self.assertEqual(patch[:6], ["-n", "argocd", "patch", "application", "mailu", "--type"])
        return json.loads(patch[patch.index("-p") + 1])

    def test_sync_copies_the_sync_options_of_the_application(self):
        result = self.run_script("h3x-sync", "mailu", OPTIONS_OUT='["FailOnSharedResource=true","ServerSideApply=true"]')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.patch_body(), {"operation": {
            "initiatedBy": {"username": "owner"},
            "sync": {"prune": True, "syncOptions": ["FailOnSharedResource=true", "ServerSideApply=true"]}}})

    def test_sync_with_no_sync_options(self):
        result = self.run_script("h3x-sync", "mailu")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.patch_body()["operation"]["sync"]["syncOptions"], [])

    def test_no_sync_while_an_operation_is_in_work(self):
        result = self.run_script("h3x-sync", "mailu", OPERATION_OUT='{"sync":{"prune":true}}')
        self.assertEqual(result.returncode, 1)
        self.assertFalse([c for c in self.calls() if "patch" in c])

    def test_no_sync_when_the_application_is_not_read(self):
        for answers in ({"OPERATION_RC": 1}, {"OPTIONS_RC": 1}):
            with self.subTest(answers=answers):
                self.log.unlink(missing_ok=True)
                result = self.run_script("h3x-sync", "mailu", **answers)
                self.assertEqual(result.returncode, 1)
                self.assertFalse([c for c in self.calls() if "patch" in c])

    def test_one_application_name_only(self):
        for args in ((), ("a", "b"), ("",), ("-A",), ("--all",), ("Mailu",), ("mailu;id",), ("a b",)):
            with self.subTest(args=args):
                result = self.run_script("h3x-sync", *args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(self.calls(), [])

    def test_failed_patch_fails(self):
        result = self.run_script("h3x-sync", "mailu", PATCH_RC=1)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("started", result.stdout)


if __name__ == "__main__":
    unittest.main()
