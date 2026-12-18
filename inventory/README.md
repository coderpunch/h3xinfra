# Ansible inventory

`production/` is an example inventory. Configure it for your cluster before
you use it. If this repository is a submodule, use the root inventory of the
private repository. The submodule inventory is not a second production input.

| Path under `production/` | Owns |
| --- | --- |
| `hosts.yml` | The `server` and `agent` groups, SSH connections, the apt upgrade time of each node (`apt_upgrade_time`) and the local virtual host `k8s` |
| `group_vars/all/main.yml`, `network.yml` | Shared settings, the optional list `gitops_owned` and networks |
| `group_vars/all/versions.yml` | Central chart and image pins |
| `group_vars/all/secrets.yml` | Shared Vault-encrypted values |
| `group_vars/k3s_cluster/main.yml` | Node and K3s configuration |
| `host_vars/k8s/*.yml` | Platform service settings |

The `k8s` host uses `ansible_connection: local`. Thus, Kubernetes tasks run
on the Ansible controller. A play that targets `k8s` gets its service
variables directly. Other plays can reference `hostvars['k8s']` if necessary.

Keep all credentials encrypted with Ansible Vault. This also applies to
service-specific secrets next to their service settings. `ansible.cfg` uses
`bin/h3xinfra-vault-pass` to get the Vault password. Never commit the Vault
password.

Run Ansible from the repository root with its `ansible.cfg`, or pass the
inventory explicitly:

```bash
ansible-inventory -i inventory/production --graph
ansible-playbook -i inventory/production playbooks/stack-standup.yml
```

See the [operations guide](../docs/operations.md) for layer deployment,
teardown confirmation and host-key verification.

## Components that a GitOps tool owns

`gitops_owned` is an optional list of component names. The default is an
empty list. With the default, Ansible deploys each layer of the stack.

Add the name of a component when a GitOps tool owns its objects. For example,
Argo CD can deploy the component from a Git repository.
`playbooks/stack-standup.yml` then skips the layer of that component. It also
skips the cluster connection play that the layer imports.

```yaml
gitops_owned:
  - kured
```

Write the value as a YAML list, also for one name. The playbooks do not check
the type of the value. If the value is a string, the condition does a text
search in that string. Then the stack can skip a layer with no message.

Set the list in `group_vars/all/main.yml`. The condition applies to each play
of a layer, and these plays run on different hosts. Each host must get the
same list.

The name of a component is the name of its layer directory without the number:

| Name | Layer playbook |
| --- | --- |
| `priorityclasses` | `playbooks/01-priorityclasses/standup.yml` |
| `cilium` | `playbooks/02-cilium/standup.yml` |
| `metallb` | `playbooks/03-metallb/standup.yml` |
| `health` | `playbooks/04-health/standup.yml` |
| `certmanager` | `playbooks/05-certmanager/standup.yml` |
| `externaldns` | `playbooks/06-externaldns/standup.yml` |
| `gateway` | `playbooks/07-gateway/standup.yml` |
| `smb` | `playbooks/08-smb/standup.yml` |
| `longhorn` | `playbooks/09-longhorn/standup.yml` |
| `kured` | `playbooks/10-kured/standup.yml` |
| `intel-gpu` | `playbooks/10-intel-gpu/standup.yml` |
| `mailu` | `playbooks/10-mailu/standup.yml` |
| `keycloak` | `playbooks/10-keycloak/standup.yml` |
| `argocd` | `playbooks/10-argocd/standup.yml` |

The public stack does not import the last two layers. A stack that imports
them must give each import the same line:

```yaml
- import_playbook: 10-keycloak/standup.yml
  when: "'keycloak' not in (gitops_owned | default([]))"
```

These parts have no name, because they stay with Ansible:

- The node layers `00-prep` and `01-k3s`, with `01-k3s/coredns.yml`.
- The utilities in `99-utils`.
- The Keycloak realm playbook `playbooks/10-keycloak/realm.yml`.

Obey these rules:

- Add the name before the GitOps tool does its first sync of the component.
  Then each object has one owner at each time.
- To give a component back to Ansible, first stop the sync of the GitOps
  tool. Then remove the name.
- Make sure that each name is correct. The playbooks do not check the names.
  A name that is not in the table has no effect.
- Do not run the `standup.yml` or the `teardown.yml` of a layer in the list.
  Only `stack-standup.yml` reads the list. A direct run of a layer playbook
  changes or removes the objects of the GitOps tool.
- `stack-teardown.yml` does not read the list. It removes the layers and
  K3s from all nodes.
- The condition also skips the cluster connection play of the layer
  (`playbooks/99-utils/kube-connect.yml`). In `stack-standup.yml`,
  `01-k3s/coredns.yml` has its own connection play and no condition. If a
  play of your stack uses the kubeconfig, import
  `99-utils/kube-connect.yml` before that play with no condition.
