"""Check the split of standup.yml (operator and charts) and realm.yml (Terraform plan).

Parses the files only. No Ansible playbook and no Terraform command runs.
"""
from pathlib import Path
import unittest

import yaml

LAYER = Path(__file__).resolve().parents[1]
STANDUP = yaml.safe_load((LAYER / "standup.yml").read_text())
REALM = yaml.safe_load((LAYER / "realm.yml").read_text())
TFVARS = "{{ terraform_dir }}/terraform.tfvars.json"


def terraform_commands(plays):
    """Return the argv of each task that runs the terraform binary."""
    commands = []
    for play in plays:
        for task in play.get("tasks", []):
            argv = task.get("ansible.builtin.command", {}).get("argv", [])
            if argv[:1] == ["terraform"]:
                commands.append(argv)
    return commands


class RealmSplit(unittest.TestCase):
    def test_standup_keeps_only_the_operator_and_chart_play(self):
        self.assertEqual([play.get("import_playbook") or play["name"] for play in STANDUP],
                         ["../99-utils/kube-connect.yml", "Deploy Keycloak (Operator + CNPG)"])
        # The parsed tasks, without the comments.
        tasks = yaml.safe_dump(STANDUP)
        self.assertFalse("terraform" in tasks or "tfvars" in tasks, "standup.yml must not run Terraform")

    def test_realm_playbook_is_one_play_without_a_cluster_connection(self):
        # A stack imports realm.yml when a GitOps tool owns the Keycloak
        # releases. Thus, it must not import kube-connect or deploy an object.
        self.assertEqual(len(REALM), 1)
        play = REALM[0]
        self.assertNotIn("import_playbook", play)
        self.assertNotIn("when", play)
        self.assertEqual(play["hosts"], "k8s")
        self.assertEqual(play["vars"], {"terraform_dir": "{{ playbook_dir }}/terraform",
                                        "terraform_state_dir": "/h3xinfra/state/keycloak"})
        for task in play["tasks"]:
            self.assertFalse({"kubernetes.core.k8s", "kubernetes.core.helm"} & task.keys(), task["name"])
            self.assertNotIn("gitops_owned", str(task.get("when", "")))

    def test_realm_playbook_plans_and_never_applies(self):
        self.assertFalse("community.general.terraform" in yaml.safe_dump(REALM),
                         "realm.yml must not use the Terraform module: its default state applies")
        commands = terraform_commands(REALM)
        self.assertEqual([argv[1] for argv in commands], ["init", "plan"])
        plan = commands[1]
        self.assertEqual(plan, ["terraform", "plan", "-input=false", "-no-color", "-detailed-exitcode",
                                f"-var-file={TFVARS}"])
        tasks = {task["name"]: task for task in REALM[0]["tasks"]}
        task = tasks["Plan the Terraform configuration"]
        self.assertEqual(task["ansible.builtin.command"]["chdir"], "{{ terraform_dir }}")
        # Exit code 2 of -detailed-exitcode: the plan has changes.
        self.assertEqual(task["changed_when"], "realm_plan.rc == 2")
        self.assertEqual(task["failed_when"], "realm_plan.rc not in [0, 2]")
        # The plan is the output of the playbook: no_log would hide it.
        self.assertNotIn("no_log", task)
        self.assertEqual(tasks["Show the Terraform plan"]["ansible.builtin.debug"],
                         {"var": "realm_plan.stdout_lines"})

    def test_plan_reads_the_rendered_variables_file(self):
        tasks = [task["name"] for task in REALM[0]["tasks"]]
        render = REALM[0]["tasks"][tasks.index("Render Terraform variables file")]
        self.assertEqual(render["ansible.builtin.copy"]["dest"], TFVARS)
        self.assertEqual(render["ansible.builtin.copy"]["mode"], "0600")
        self.assertLess(tasks.index("Render Terraform variables file"), tasks.index("Initialize Terraform"))
        self.assertLess(tasks.index("Initialize Terraform"), tasks.index("Plan the Terraform configuration"))
        # The inputs of the realm. A change here changes the plan.
        content = render["ansible.builtin.copy"]["content"]
        for line in ("'keycloak_url': keycloak.issuer_url_base,",
                     "'keycloak_admin_username': keycloak.admin.username,",
                     "'keycloak_admin_password': keycloak.admin.password,",
                     "'realm_name': keycloak.realm.name,",
                     "'realm_display_name': keycloak.realm.display_name,",
                     "'smtp': keycloak.realm.smtp,",
                     "'clients': keycloak.clients | default([]),",
                     "'groups': keycloak.groups | default([])"):
            self.assertIn(line, content)
        self.assertEqual(content.count("': "), 8)


if __name__ == "__main__":
    unittest.main()
