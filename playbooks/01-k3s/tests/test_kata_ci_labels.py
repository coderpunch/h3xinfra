"""Test the scheduling decision with synthetic Nodes and a temporary Kata tree."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playbook_helpers import LAYER, environment, evaluate, load, render_vars, when_true  # noqa: E402
from test_kata_ci import LIVE_RUNTIME, crictl_info  # noqa: E402

LABEL = "h3xinfra.io/kata-ci"
PLAY, = load(LAYER / "kata-ci-labels.yml")
TASKS = PLAY["tasks"]
CHECK, REPORT, WRITE = TASKS[-3:]
MUTATE, READ, VERIFY = WRITE["block"]


def node(enabled=True, labels=None, check=False, boot="boot1"):
    metadata = {"name": "worker", "uid": "abc", "resourceVersion": "931", "labels": labels or {}}
    status = {"nodeInfo": {"bootID": boot, "architecture": "amd64"},
              "conditions": [{"type": "Ready", "status": "True"}]}
    values = {"ansible_check_mode": check, "inventory_hostname_short": "worker",
              "kata_ci_hostname": {"stdout": "worker"}, "kata_ci_boot": {"stdout": "boot1"},
              "kata_ci_before": {"stdout": json.dumps({"metadata": metadata, "status": status})}}
    if enabled is not None:
        values["kata_ci_enabled"] = enabled
    return render_vars(PLAY["vars"], values)


def passes(task, ctx):
    tests = task["ansible.builtin.assert"]["that"]
    ctx = render_vars(task.get("vars", {}), ctx)
    return all(evaluate(expr, **ctx) for expr in (tests if isinstance(tests, list) else [tests]))


class LabelTests(unittest.TestCase):
    def test_separate_from_install_and_serial(self):
        self.assertEqual(PLAY["hosts"], "k3s_cluster")
        self.assertEqual((PLAY["serial"], PLAY["max_fail_percentage"]), (1, 0))
        self.assertNotIn("kata-ci-labels.yml", (LAYER / "standup.yml").read_text())
        self.assertEqual(READ["ansible.builtin.command"], TASKS[4]["ansible.builtin.command"])
        for task in (TASKS[4], READ, MUTATE):
            self.assertEqual(task["delegate_to"], "{{ groups['server'][0] }}")
        for task in [*TASKS[:6], *CHECK["block"]]:
            if "ansible.builtin.assert" not in task:
                self.assertFalse(task["changed_when"])
                self.assertFalse(task["check_mode"])

    def test_only_an_explicit_false_can_remove_a_label(self):
        self.assertFalse(passes(TASKS[0], node("false")))
        self.assertFalse(passes(TASKS[5], node(boot="wrong")))
        self.assertFalse(passes(TASKS[5], node(labels={LABEL: "false"})))
        self.assertFalse(passes(TASKS[5], node(None, {LABEL: "true"})))
        self.assertTrue(passes(TASKS[5], node(False, {LABEL: "true"})))
        self.assertFalse(when_true(CHECK, node(False, {LABEL: "true"})))
        self.assertFalse(when_true(WRITE, node(None)))

    def test_idempotence_check_mode_and_exact_write(self):
        for enabled in (True, False):
            for current in (True, False):
                for check_mode in (True, False):
                    ctx = node(enabled, {LABEL: "true"} if current else {}, check_mode)
                    self.assertEqual(when_true(WRITE, ctx), enabled != current and not check_mode)
                    self.assertEqual(when_true(REPORT, ctx), enabled != current and check_mode)
                    self.assertEqual(when_true(CHECK, ctx), enabled)
            arguments = MUTATE["ansible.builtin.command"]["argv"]
            argv = [environment(False).from_string(arg).render(ctx) for arg in arguments]
            self.assertEqual(argv, ["k3s", "kubectl", "label", "node", "worker",
                                    LABEL + ("=true" if enabled else "-"), "--resource-version=931",
                                    "--field-manager=h3xinfra-kata-ci"])
            for uid, present in (("abc", True), ("abc", False), ("wrong", enabled)):
                metadata = {"uid": uid, "labels": {LABEL: "true"} if present else {}}
                ctx["kata_ci_after"] = {"stdout": json.dumps({"metadata": metadata})}
                self.assertEqual(passes(VERIFY, ctx), uid == "abc" and present == enabled)

    def test_ready_arch_and_runtime(self):
        ready, _, _, handler = CHECK["block"]
        ctx = node()
        self.assertTrue(passes(ready, ctx))
        status = ctx["kata_ci_node"]["status"]
        status["nodeInfo"]["architecture"] = "arm64"
        self.assertFalse(passes(ready, ctx))
        status["nodeInfo"]["architecture"] = "amd64"
        status["conditions"][0]["status"] = "False"
        self.assertFalse(passes(ready, ctx))
        self.assertTrue(passes(handler, {"kata_ci_info": crictl_info(LIVE_RUNTIME)}))
        for key, bad in (("runtimePath", "/other"), ("privileged_without_host_devices", False),
                         ("PodAnnotations", ["*"]), ("ContainerAnnotations", ["*"])):
            self.assertFalse(passes(handler, {"kata_ci_info": crictl_info({**LIVE_RUNTIME, key: bad})}))

    def test_release_guard_in_temporary_tree(self):
        script = CHECK["block"][1]["ansible.builtin.shell"]["cmd"]
        script = environment(False).from_string(script).render()
        # A local character device stands in for KVM. No host runtime is probed.
        script = script.replace("/dev/kvm", "/dev/null").replace("/opt/", "./opt/").replace("/etc/", "./etc/")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            active = root / "opt/kata"
            release = root / "opt/kata-releases/4.4.0"
            release.mkdir(parents=True)
            # Match the absolute release path with the original guard.
            script = script.replace("./opt/", f"{tmp}/opt/")

            def accepts():
                return subprocess.run(["bash", "-c", script], cwd=tmp, capture_output=True).returncode == 0

            self.assertFalse(accepts())
            active.symlink_to(release)
            self.assertFalse(accepts())
            config = "share/defaults/kata-containers/runtime-rs"
            for name in ("runtime-rs/bin/containerd-shim-kata-v2", "bin/qemu-system-x86_64", "libexec/virtiofsd",
                         f"{config}/configuration-qemu-runtime-rs.toml", "share/kata-containers/vmlinux.container",
                         "share/kata-containers/kata-containers.img"):
                path = release / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture")
                path.chmod(0o755)
            hardening = root / "etc/h3xinfra/kata-ci-hardening.toml"
            hardening.parent.mkdir(parents=True)
            hardening.write_text("local")
            dropin = release / config / "config.d/50-h3xinfra-kata-ci.toml"
            dropin.parent.mkdir()
            dropin.write_text("wrong")
            self.assertFalse(accepts())
            dropin.write_text("local")
            self.assertTrue(accepts())
            dropin.with_name("extra.toml").touch()
            self.assertFalse(accepts())


if __name__ == "__main__":
    unittest.main()
