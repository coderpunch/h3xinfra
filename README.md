# H3x Infra Kubernetes Cluster

## Overview

Use this repository to prepare the nodes and install K3s.
The example inventory uses IPv4 and IPv6. It disables Flannel.
You must supply the CNI, platform services and applications separately.
For a new cluster, install a CNI before you scale CoreDNS.
The [Keycloak realm module](playbooks/10-keycloak/README.md) needs a
Keycloak server and its own protected state.

## Documentation

- [Architecture](docs/architecture.md) - Detailed cluster architecture
- [Operations](docs/operations.md) - Operation procedures
- [How to contribute](CONTRIBUTING.md) - Pull requests, checks, secrets, Renovate and the documentation style


## Project Structure

| Path | Purpose |
| --- | --- |
| [inventory](inventory/README.md) | Example inventory and variable layout |
| [stack-standup.yml](playbooks/stack-standup.yml) | Node preparation, K3s installation, connection and status |
| [00-prep](playbooks/00-prep/standup.yml) | Operating system, storage and node settings |
| [01-k3s](playbooks/01-k3s/README.md) | K3s install, restart checks, API settings and node utilities |
| [10-keycloak](playbooks/10-keycloak/README.md) | Realm, clients and groups in Terraform |
| [99-utils](playbooks/99-utils/) | Connection, checks and maintenance |

## Continuous Integration

`.github/workflows/ci.yml` checks each pull request and each push to `main`.
It also runs weekly or on demand. It does not need a cluster or the
credentials of a private repository. The `minimal` job runs these checks:

- `renovate-config-validator`
- yamllint
- Installation of the packages in `requirements.txt` and `requirements.yml`
- `ansible-playbook --syntax-check` against `inventory/production`
- Local behavior tests in each `playbooks/*/tests` directory
- `terraform validate` for `playbooks/10-keycloak/terraform`

Require the `ci-ok` check on `main`.
GitHub merges [most Renovate updates](CONTRIBUTING.md#renovate)
after this check passes. See the tool pins and their `# renovate:`
markers at the top of the workflow.

## Maintenance

See the [Operations Guide](docs/operations.md) for detailed maintenance procedures.

## Requirements

- SSH access to all nodes with the login 'ansible'
- Ansible on the Ansible controller
- kubectl for the cluster checks
- A correctly configured inventory in `inventory/production/` (see `inventory/README.md`)
- An Ansible Vault password file for encrypted secrets

The connection playbook can replace `~/.kube/config`. `KUBECONFIG` and `K8S_AUTH_KUBECONFIG` must be
unset, or they must name that exact absolute file. The playbooks reject file
lists and other paths. Before they configure the connection, they also reject
separate context overrides. To use the configured current context, run:

```bash
unset KUBECONFIG K8S_AUTH_KUBECONFIG K8S_AUTH_CONTEXT HELM_KUBECONTEXT
```

## Development Environment

This project includes a complete devcontainer configuration. The devcontainer gives the same development environment on all computers.

### Using the Devcontainer

The devcontainer gives these items:
- **Ubuntu 24.04 (noble)** base environment
- **Pre-installed tools**: Ansible, kubectl, Helm, Docker CLI
- **Integrated scripts**: All `bin/` scripts are available in PATH
- **SSH key mount**: The SSH keys of your computer are available at `/tmp/host-ssh`
- **Persistent history**: The Bash history stays after a container rebuild

### Setup

1. **Prerequisites**: Install Docker and VS Code with the Dev Containers extension.
2. **Open in container**: In VS Code, use the "Reopen in Container" command.
3. **SSH configuration**: The container mounts your SSH keys from your computer automatically.
4. **Environment**: All infrastructure management commands are available immediately.

### Available Commands

In the devcontainer, you can use these commands directly:
```bash
h3xinfra-deploy-stack      # Prepare the nodes and install K3s
kube-connect              # Connect to Kubernetes cluster
h3xinfra-gen-pass [name]   # Generate a named vault-encrypted password
```

## Quick Start

1. Configure the [inventory](inventory/README.md). Verify SSH host keys.
   Supply the Vault password on the controller. Keep it outside Git.
2. Review the [K3s prerequisites](playbooks/01-k3s/README.md).
   Check the target inventory and the cluster endpoint. Back up the
   kubeconfig before you start. The connection play can replace it.
3. For a new installation, run `h3xinfra-deploy-stack` from the
   devcontainer. This command uses one Ansible fork.
4. Install the CNI separately. Verify access to the API. Check the
   nodes with `kubectl get nodes`. Require `Ready` on each node.
5. Check that two nodes can run CoreDNS. Then run
   `ansible-playbook -i inventory/production playbooks/01-k3s/coredns.yml --forks 1`.
   For one node, set `coredns.replicas` to `1` first.
6. Verify the DNS Pods. Test a DNS query from a Pod.
   Use your platform procedure for all other services.
