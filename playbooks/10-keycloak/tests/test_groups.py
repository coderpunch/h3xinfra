"""Test mocked Keycloak client/group/reset-flow/events plans and the groups tfvars pass-through."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

import jinja2
import yaml


LAYER = Path(__file__).resolve().parents[1]
TERRAFORM = os.environ.get("TERRAFORM") or shutil.which("terraform") or "terraform"
# Only the realm, client, group, scope, authentication flow and events files. No
# backend, state, tfvars or real provider calls can enter this test.
MODULE_FILES = ("providers.tf", "variables.tf", "realm.tf", "clients.tf", "groups.tf",
                "kubernetes_oidc.tf", "mfa.tf", "reset_credentials.tf", "events.tf",
                ".terraform.lock.hcl")


class KeycloakGroupsTests(unittest.TestCase):
    def test_terraform_contracts(self):
        source = LAYER / "terraform"
        with tempfile.TemporaryDirectory(prefix="h3x-keycloak-groups-") as directory:
            target = Path(directory)
            for name in MODULE_FILES:
                shutil.copyfile(source / name, target / name)
            (target / "modules" / "mfa-flow").mkdir(parents=True)
            shutil.copyfile(source / "modules" / "mfa-flow" / "main.tf", target / "modules" / "mfa-flow" / "main.tf")
            (target / "tests").mkdir()
            for test in sorted((LAYER / "tests").glob("*.tftest.hcl")):
                shutil.copyfile(test, target / "tests" / test.name)
            env = dict(os.environ, TF_DATA_DIR=str(target / ".terraform"), TF_IN_AUTOMATION="1", TF_INPUT="0")
            # init downloads the providers from GitHub when no plugin cache has
            # them. GitHub sometimes refuses a download for a short time
            # ("618 jwt:expired"), or the download stops and init does not end.
            # Thus, if init fails or does not end in 90 s, try it again after
            # 5 s and after 15 s. The 3 attempts fit in the 15 min CI job.
            # "terraform test" uses mock providers only.
            for wait in (5, 15, 0):
                try:
                    result = self.terraform(["init", "-backend=false", "-lockfile=readonly"], target, env, 90)
                except subprocess.TimeoutExpired as error:
                    result = subprocess.CompletedProcess(error.cmd, 1, "", f"terraform init timed out after {error.timeout} s")
                if result.returncode == 0 or not wait:
                    break
                time.sleep(wait)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = self.terraform(["test"], target, env, 300)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def terraform(self, arguments, directory, env, timeout):
        return subprocess.run([TERRAFORM, *arguments, "-no-color"], cwd=directory, env=env,
                              capture_output=True, text=True, timeout=timeout)

    def render_tfvars(self, keycloak):
        plays = yaml.safe_load((LAYER / "realm.yml").read_text())
        tasks = [task for play in plays for task in play.get("tasks", [])]
        task = next(task for task in tasks if task.get("name") == "Render Terraform variables file")
        self.assertTrue(task.get("no_log"), "the tfvars task renders secrets and must set no_log")
        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        env.filters["to_nice_json"] = lambda value: json.dumps(value, indent=4, sort_keys=True)
        return json.loads(env.from_string(task["ansible.builtin.copy"]["content"]).render(keycloak=keycloak))

    def test_realm_playbook_passes_groups_to_terraform(self):
        keycloak = {
            "issuer_url_base": "https://keycloak.example.invalid",
            "admin": {"username": "admin", "password": "FAKE"},
            "realm": {"name": "test", "display_name": "Test", "smtp": {}},
        }
        self.assertEqual(self.render_tfvars(keycloak)["groups"], [])
        groups = [
            {"name": "report-editors", "client_roles": {"reports-cms": ["report-editor"]}},
            {"name": "report-publishers", "client_roles": {"reports-cms": ["report-publisher"]}, "members": ["alice"]},
        ]
        self.assertEqual(self.render_tfvars(dict(keycloak, groups=groups))["groups"], groups)

    def test_tfvars_tag_renders_without_a_terraform_run(self):
        # The README import steps run realm.yml with --tags keycloak-tfvars.
        # That run must render terraform.tfvars.json and must not run Terraform.
        plays = yaml.safe_load((LAYER / "realm.yml").read_text())
        tagged = []
        for play in plays:
            self.assertNotIn("keycloak-tfvars", play.get("tags", []), "tag the tasks, not a play")
            for task in play.get("tasks", []):
                tags = task.get("tags", [])
                tags = [tags] if isinstance(tags, str) else tags
                self.assertNotIn("always", tags)
                if "keycloak-tfvars" in tags:
                    tagged.append(task["name"])
                    self.assertNotIn("community.general.terraform", task)
                    self.assertNotIn("ansible.builtin.command", task)
        self.assertEqual(tagged, [
            "Ensure Terraform workspace directory exists",
            "Ensure Terraform state directory exists on NAS",
            "Render Terraform variables file",
        ])


if __name__ == "__main__":
    unittest.main()
