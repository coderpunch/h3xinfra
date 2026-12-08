"""Checks of the Intel GPU device plugin chart and playbook. No cluster needed."""

import json
import os
from pathlib import Path
import re
import subprocess
import unittest

import jinja2
import yaml


LAYER = Path(__file__).resolve().parents[1]
CHART = LAYER / "charts/h3xinfra-intel-gpu-main"
TAG = "0.37.3@sha256:" + "0" * 64


def render(values):
    result = subprocess.run(
        [os.environ.get("HELM", "helm"), "template", "t", str(CHART), "-n", "intel-gpu", "-f", "-"],
        input=json.dumps(values), capture_output=True, text=True, timeout=30,
    )
    return result, [doc for doc in yaml.safe_load_all(result.stdout or "") if isinstance(doc, dict)]


def kinds(docs, kind):
    return [d for d in docs if d.get("kind") == kind]


class ChartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result, cls.docs = render({"image": {"tag": TAG}})
        assert result.returncode == 0, result.stderr
        cls.ds = kinds(cls.docs, "DaemonSet")[0]
        cls.pod = cls.ds["spec"]["template"]["spec"]
        cls.container = cls.pod["containers"][0]

    def test_objects(self):
        self.assertEqual(sorted(d["kind"] for d in self.docs), ["CiliumNetworkPolicy", "DaemonSet"])
        for doc in self.docs:
            self.assertEqual(doc["metadata"]["namespace"], "intel-gpu")

    def test_image_needs_a_tag(self):
        result, _ = render({})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("image.tag is required", result.stderr)
        self.assertEqual(self.container["image"], f"intel/intel-gpu-plugin:{TAG}")

    def test_pod_has_no_api_token_and_no_privilege(self):
        self.assertIs(self.pod["automountServiceAccountToken"], False)
        self.assertNotIn("hostNetwork", self.pod)
        self.assertNotIn("hostPID", self.pod)
        sc = self.container["securityContext"]
        self.assertIs(sc["readOnlyRootFilesystem"], True)
        self.assertIs(sc["allowPrivilegeEscalation"], False)
        self.assertEqual(sc["capabilities"], {"drop": ["ALL"]})
        self.assertNotIn("privileged", sc)
        self.assertEqual(sc["seccompProfile"], {"type": "RuntimeDefault"})

    def test_host_paths(self):
        volumes = {v["name"]: v["hostPath"]["path"] for v in self.pod["volumes"]}
        self.assertEqual(volumes, {"devfs": "/dev", "kubeletsockets": "/var/lib/kubelet/device-plugins",
                                   "cdipath": "/var/run/cdi"})
        mounts = {m["name"]: m for m in self.container["volumeMounts"]}
        self.assertIs(mounts["devfs"]["readOnly"], True)
        self.assertEqual(mounts["devfs"]["recursiveReadOnly"], "Enabled")
        self.assertEqual(mounts["devfs"]["mountPath"], "/host/dev")
        self.assertIn("-prefix=/host", self.container["args"])

    def test_scheduling(self):
        self.assertEqual(self.pod["nodeSelector"], {"kubernetes.io/arch": "amd64"})
        self.assertEqual(self.pod["priorityClassName"], "h3xinfra-platform-critical")
        classes = yaml.safe_load((LAYER.parent / "01-priorityclasses/standup.yml").read_text())
        names = [t["kubernetes.core.k8s"]["definition"]["metadata"]["name"]
                 for p in classes for t in p.get("tasks", [])
                 if t.get("kubernetes.core.k8s", {}).get("definition", {}).get("kind") == "PriorityClass"]
        self.assertIn(self.pod["priorityClassName"], names)
        self.assertIn("-shared-dev-num=1", self.container["args"])
        _, docs = render({"image": {"tag": TAG}, "sharedDevNum": 2})
        self.assertIn("-shared-dev-num=2", kinds(docs, "DaemonSet")[0]["spec"]["template"]["spec"]["containers"][0]["args"])

    def test_network_policy_denies_all(self):
        spec = kinds(self.docs, "CiliumNetworkPolicy")[0]["spec"]
        self.assertEqual(spec["endpointSelector"]["matchLabels"],
                         self.ds["spec"]["selector"]["matchLabels"])
        self.assertEqual(spec["enableDefaultDeny"], {"ingress": True, "egress": True})
        self.assertEqual(spec["ingress"], [])
        self.assertEqual(spec["egress"], [])


class PlaybookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plays = yaml.safe_load((LAYER / "standup.yml").read_text())
        cls.tasks = {t["name"]: t for p in cls.plays for t in p.get("tasks", [])}

    def test_namespace_is_privileged_for_host_paths(self):
        labels = self.tasks["Create the Intel GPU plugin namespace"]["kubernetes.core.k8s"]["definition"]["metadata"]["labels"]
        self.assertEqual(labels["pod-security.kubernetes.io/enforce"], "privileged")
        self.assertEqual(labels["pod-security.kubernetes.io/warn"], "restricted")

    def test_image_pin_check(self):
        that = self.tasks["Check the image pin"]["ansible.builtin.assert"]["that"]
        pattern = re.search(r"'regex', '([^']+)', match_type='fullmatch'", " ".join(that)).group(1)
        for good in (TAG, "0.38.0@sha256:" + "a" * 64):
            self.assertIsNotNone(re.fullmatch(pattern, good), good)
        for bad in ("0.37.3", "latest", "0.37.3@sha256:abc", TAG + "\n", "0.37.3@sha256:" + "A" * 64):
            self.assertIsNone(re.fullmatch(pattern, bad), bad)

    def test_wait_counts_only_nodes_with_a_gpu(self):
        task = self.tasks["Wait until enough nodes advertise an Intel GPU"]
        env = jinja2.Environment()
        env.filters["dict2items"] = lambda d: [{"key": k, "value": v} for k, v in d.items()]
        env.filters["flatten"] = lambda lists: [x for sub in lists for x in sub]
        until = env.compile_expression(task["until"])

        def nodes(*values):
            return {"resources": [{"status": {"allocatable": {"cpu": "20"} if v is None
                                              else {"cpu": "20", "gpu.intel.com/i915": v}}} for v in values]}

        for values, need, expected in (
                (("1", "1", "1"), 3, True),
                (("1", "1", None), 3, False),
                (("1", "0", "1"), 3, False),
                (("0", None, None), 1, False),
                (("1", None, None), 1, True),
                ((None, None, None), 1, False)):
            with self.subTest(values=values, need=need):
                result = until(intel_gpu_nodes=nodes(*values), intel_gpu={"min_gpu_nodes": need})
                self.assertIs(bool(result), expected)

    def test_stack_imports_the_layer_after_kured(self):
        plays = yaml.safe_load((LAYER.parent / "stack-standup.yml").read_text())
        names = [p.get("import_playbook") for p in plays]
        self.assertIn("10-intel-gpu/standup.yml", names)
        self.assertGreater(names.index("10-intel-gpu/standup.yml"), names.index("10-kured/standup.yml"))

    def test_example_inventory(self):
        inv = LAYER.parents[1] / "inventory/production"
        gpu = yaml.safe_load((inv / "host_vars/k8s/intel_gpu.yml").read_text())["intel_gpu"]
        self.assertEqual(gpu["namespace"], "intel-gpu")
        versions = yaml.safe_load((inv / "group_vars/all/versions.yml").read_text())
        self.assertRegex(versions["image_versions"]["intel_gpu_plugin"], r"^[0-9][0-9.]*@sha256:[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
