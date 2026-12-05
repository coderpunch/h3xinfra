"""Static checks for bundled-manifests.yml (skip files of bundled K3s manifests).

The play vars and the task expressions are rendered with plain Jinja2 plus
small stand-ins for the Ansible filters and tests that they use. No hosts are
contacted.
"""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playbook_helpers import LAYER, environment, evaluate, load, render_vars, when_true  # noqa: E402


PLAYBOOK = LAYER / "bundled-manifests.yml"
STANDUP = LAYER / "standup.yml"
MANIFESTS = "/var/lib/rancher/k3s/server/manifests"
ABSENT = object()


class BundledManifestsPlaybook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.play = load(PLAYBOOK)[0]
        cls.tasks = {t["name"]: t for t in cls.play["tasks"]}

    def resolve(self, names=ABSENT, **context):
        """Render the play vars as Ansible would. ABSENT: the variable is not set."""
        if names is not ABSENT:
            context["k3s_skip_manifests"] = names
        return render_vars(self.play["vars"], context)

    def names_ok(self, names):
        task = self.tasks["Check the names in k3s_skip_manifests"]
        context = self.resolve(names)
        return all(evaluate(c, **context) for c in task["ansible.builtin.assert"]["that"])

    def removed(self, names, found):
        """The file names that the removal task deletes, or None when it is skipped."""
        task = self.tasks["Remove the skip files that are not in the list"]
        context = self.resolve(names, k3s_skip_found={"files": [{"path": f"{MANIFESTS}/{n}"} for n in found]})
        if not when_true(task, context):
            return None
        return environment().compile_expression(task["loop"].strip("{} "))(**context)

    def test_standup_imports_the_playbook_before_any_k3s_restart(self):
        plays = load(STANDUP)
        imports = [i for i, p in enumerate(plays) if p.get("import_playbook") == "bundled-manifests.yml"]
        self.assertEqual(len(imports), 1)
        restarts = [i for i, p in enumerate(plays)
                    if p.get("import_playbook") in ("registries.yml", "kata-ci.yml")
                    or any(r.get("role") == "k3s.orchestration.prereq" for r in p.get("roles", []))]
        self.assertEqual(len(restarts), 3)
        self.assertLess(imports[0], min(restarts))

    def test_play_runs_on_the_servers_without_a_restart(self):
        self.assertEqual(self.play["hosts"], "server")
        self.assertIs(self.play["become"], True)
        self.assertIs(self.play["any_errors_fatal"], True)
        self.assertEqual(self.resolve()["k3s_manifests_dir"], MANIFESTS)
        self.assertEqual(list(self.tasks)[0], "Check the names in k3s_skip_manifests")
        modules = {next(k for k in t if k.startswith("ansible.")) for t in self.play["tasks"]}
        self.assertEqual(modules, {"ansible.builtin.assert", "ansible.builtin.file",
                                   "ansible.builtin.find", "ansible.builtin.copy"})

    def test_names(self):
        for good in (["gateway-api-crd"], ["traefik", "metrics-server"], [], None, ABSENT):
            with self.subTest(good=good):
                self.assertTrue(self.names_ok(good))
        for bad in ("gateway-api-crd", {"a": "b"}, ["../etc/x"], ["a/b"], ["gateway-api-crd.yaml"],
                    ["Traefik"], [""], ["-x"], ["gateway-api-crd\n"]):
            with self.subTest(bad=bad):
                self.assertFalse(self.names_ok(bad))

    def test_skip_file_task(self):
        task = self.tasks["Write a skip file for each name in the list"]
        self.assertEqual(task["ansible.builtin.copy"], {
            "content": "", "dest": "{{ k3s_manifests_dir }}/{{ item }}",
            "owner": "root", "group": "root", "mode": "0644",
        })
        self.assertEqual(task["loop"], "{{ k3s_skip_files }}")
        context = self.resolve(["gateway-api-crd", "traefik"])
        self.assertEqual(context["k3s_skip_files"], ["gateway-api-crd.yaml.skip", "traefik.yaml.skip"])

    def test_directories_match_k3s(self):
        task = self.tasks["Create the K3s data, server and manifests directories"]
        context = self.resolve(["gateway-api-crd"])
        env = environment()
        levels = [{k: env.from_string(v).render(context) for k, v in item.items()} for item in task["loop"]]
        self.assertEqual(levels, [
            {"path": "/var/lib/rancher/k3s", "mode": "0755"},
            {"path": "/var/lib/rancher/k3s/server", "mode": "0700"},
            {"path": MANIFESTS, "mode": "0700"},
        ])
        self.assertTrue(when_true(task, context))
        self.assertFalse(when_true(task, self.resolve([])))

    def test_find_task(self):
        task = self.tasks["Find the skip files on the node"]
        self.assertEqual(task["ansible.builtin.find"], {"paths": "{{ k3s_manifests_dir }}", "patterns": "*.yaml.skip"})
        self.assertFalse(when_true(task, self.resolve()))

    def test_removal(self):
        task = self.tasks["Remove the skip files that are not in the list"]
        self.assertEqual(task["ansible.builtin.file"], {"path": "{{ k3s_manifests_dir }}/{{ item }}", "state": "absent"})
        found = ["gateway-api-crd.yaml.skip", "traefik.yaml.skip", "coredns.yaml.skip"]
        self.assertEqual(self.removed(["gateway-api-crd"], found), ["traefik.yaml.skip", "coredns.yaml.skip"])
        self.assertEqual(self.removed([], found), found)
        self.assertEqual(self.removed(None, found), found)
        self.assertIsNone(self.removed(ABSENT, found))


if __name__ == "__main__":
    unittest.main()
