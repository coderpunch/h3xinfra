# Ansible inventory

`production/` is an example inventory. Configure it for your cluster before
you use it. If this repository is a submodule, use the root inventory of the
private repository. The submodule inventory is not a second production input.

| Path under `production/` | Owns |
| --- | --- |
| `hosts.yml` | The `server` and `agent` groups, SSH connections, the apt upgrade time of each node (`apt_upgrade_time`) and the local virtual host `k8s` |
| `group_vars/all/main.yml`, `network.yml` | Shared node settings and networks |
| `group_vars/all/secrets.yml` | Shared Vault-encrypted values |
| `group_vars/k3s_cluster/main.yml` | Node and K3s configuration |
| `host_vars/k8s/*.yml` | API endpoint check for Cilium and kured identity for the reboot utility |

The `k8s` host uses `ansible_connection: local`. Thus, Kubernetes tasks run
on the Ansible controller. A play that targets `k8s` gets its service
variables directly. Other plays can reference `hostvars['k8s']` if necessary.

Keep all credentials encrypted with Ansible Vault. This also applies to
service-specific secrets next to their service settings. `ansible.cfg` uses
`bin/h3xinfra-vault-pass` to get the Vault password. Never commit the Vault
password.

Run Ansible from the repository root with its `ansible.cfg`.
Check the inventory before you start.

```bash
ansible-inventory -i inventory/production --graph
```

For the optional [realm plan](../playbooks/10-keycloak/README.md), supply
the Keycloak variables on the local `k8s` host in your protected inventory.

For an installation, use the [operations guide](../docs/operations.md).
Install a CNI separately. Check the network before you scale CoreDNS.
The stack has no platform deployment switch.
