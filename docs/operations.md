# Operational Procedures

This document gives the usual operational procedures for the H3x Kubernetes cluster.

For development tools and the container configuration, see the
[README](../README.md#development-environment).

## Regular Maintenance

### Server Updates

Unattended upgrades install the updates of the security pocket and of the
updates pocket (`<release>-security` and `<release>-updates`). The
distribution file `50unattended-upgrades` has the release pocket and the
security pockets. `00-prep` adds the updates pocket in
`52h3xinfra-unattended-upgrades`. That file also keeps the Raspberry Pi
bootloader package `rpi-eeprom` out of the unattended upgrades. A person
installs a new bootloader, the same as a BIOS. To install all package updates
on the cluster nodes now, run this command:

```bash
ansible k3s_cluster -b -m ansible.builtin.apt -a 'update_cache=true upgrade=safe'
```

Each node starts its unattended upgrade at a fixed UTC time. Set the time in
the host variable `apt_upgrade_time` (`"HH:MM"`, in quotes). Without quotes,
YAML reads `10:30` as a number (630). `00-prep` stops on a node that does not have
a valid value. It writes the drop-in
`/etc/systemd/system/apt-daily-upgrade.timer.d/h3x.conf`:

```ini
[Timer]
OnCalendar=
OnCalendar=*-*-* 07:30 UTC
RandomizedDelaySec=0
```

- The empty `OnCalendar=` removes the vendor time (6:00).
- The vendor random delay is 60 minutes. This is longer than the 30 minutes
  between two nodes. Thus, the drop-in sets it to 0.
- The agent nodes go first and the control-plane (etcd) nodes go last. A
  package that restarts a service (for example `open-iscsi`) then does not
  restart it on all nodes in the same minute.
- After the first change, the timer can start `apt-daily-upgrade.service`
  immediately, because systemd calculates the next time from the last run. apt
  installs packages only if no unattended upgrade ran on that day (UTC).

To see the next time on a node, run `systemctl list-timers apt-daily-upgrade.timer`.

Kured reboots a node when `/run/reboot-required` exists. Livepatch is enabled
on the x86 nodes. On these nodes, Ubuntu does not create that file for a kernel
install. `00-prep` adds the kernel hook
`/etc/kernel/postinst.d/zz-h3xinfra-reboot-required`. This hook creates the
file.

Kured takes the reboot lock only from 08:00 to 12:00 UTC, on each day but
Tuesday. It checks the window only before it takes the lock. Thus, a node
that takes the lock just before 12:00 can reboot up to about 16 minutes after
12:00. This is the drain timeout (15 minutes) and the reboot delay (1
minute). Kured reboots one node at a time. After the node is Ready again,
kured keeps the lock for 20 minutes. The lock expires 45 minutes after kured
takes it. Then the next node can take the lock. Check the kured alert filter and the lock
in your platform deployment before you start node maintenance.

`00-prep` also installs `h3xinfra-patching-metrics.timer`. Every 15 minutes it
writes `/var/lib/node_exporter/textfile_collector/h3xinfra_patching.prom`:

| Metric | Value |
| --- | --- |
| `h3xinfra_unattended_upgrades_stamp_timestamp_seconds` | The mtime of `/var/lib/apt/periodic/unattended-upgrades-stamp`. After each completed unattended-upgrades run, apt touches this file. The value is 0 if the file does not exist. |
| `h3xinfra_dpkg_audit_lines` | The number of lines that `dpkg --audit` prints. The value is not 0 after an interrupted dpkg run. In this case, unattended-upgrades skips every run without an error. Fix the node by hand. |

### Cluster Status Check

To check the cluster health, run this command:

```bash
ansible-playbook playbooks/99-utils/cluster-status.yml --forks 1
```

## Utility Scripts

### Install K3s

See [Quick Start](../README.md#quick-start) for the prerequisites.
The helper `h3xinfra-deploy-stack` prepares the nodes and installs K3s.
It can replace the local kubeconfig. Use only one Ansible fork.

### Generate Passwords

To generate a password as an inline Vault-encrypted inventory variable, run the
command below. Run it from the repository root, or set `ANSIBLE_CONFIG` to the
`ansible.cfg` of the repository:

```bash
h3xinfra-gen-pass service_password
```

The optional argument is the variable name. Its default is `password`. The
command prints only the encrypted value. The helper uses the Vault password
resolver from `ansible.cfg`.

## Component Management

### Install the nodes

Verify the [inventory](../inventory/README.md) and the SSH host keys.
Check the [K3s requirements](../playbooks/01-k3s/README.md).
For a fresh installation, run this command from the repository root.

```bash
ansible-playbook -i inventory/production playbooks/stack-standup.yml --forks 1
```

The stack ends with a status check. Install the CNI separately.
The example inventory disables Flannel and keeps kube-proxy active.
Keep access to the node consoles during a network change.
Check CNI health, the API and node readiness.
Verify that two nodes can run CoreDNS. For one node,
set `coredns.replicas` to `1` before you run the next command.

```bash
ansible-playbook -i inventory/production playbooks/01-k3s/coredns.yml --forks 1
kubectl -n kube-system rollout status deployment/coredns
```

Check a DNS query from a Pod. Use your platform repository for
applications, storage and other services. Keep the
[realm plan](../playbooks/10-keycloak/README.md) separate.

### Tear Down Cluster

**WARNING.** A K3s reset can destroy the cluster and access to its data.
Never use the reset for an update, a rollback or a change of ownership.
The stack has no cleanup procedure for platform resources.
Only the owner can authorize removal. Verify the target, backups,
external services and data recovery procedure first.

Both `playbooks/stack-teardown.yml` and `playbooks/01-k3s/teardown.yml`
start with a confirmation check. Never set `confirm_destroy` in inventory.
Give the confirmation phrase only for the approved removal.

## Troubleshooting

### Host Key Changed

Ansible checks node host keys against `~/.ssh/h3xinfra_known_hosts`. SSH adds the key of a new node on the first connection. SSH stops the connection when the key of a known node changes.

To keep the keys after a devcontainer rebuild, do these steps:

1. On the node console, show the fingerprint of the host key: `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.
2. In the devcontainer, show the fingerprint that SSH recorded for the node: `ssh-keygen -F <ansible_host> -l -f ~/.ssh/h3xinfra_known_hosts`.
3. If the two fingerprints are not the same, stop. Do not copy the file.
4. Do steps 1 to 3 for each node.
5. Copy `~/.ssh/h3xinfra_known_hosts` to `ssh_known_hosts` in the secrets directory that holds `ansible_ssh_privatekey`. With the read-only mount, this directory is `/h3xinfra-secrets`. Without it, the directory is `/h3xinfra/state/secrets`.

`h3xinfra-setup-ssh` installs that copy when you create or rebuild the devcontainer. A container restart does not install it again. After you change the copy on the share, run `bash "$H3XINFRA_FOLDER/scripts/h3xinfra-setup-ssh"`.

If you move `ansible_ssh_privatekey` to another secrets directory, copy the
reviewed, nonempty `ssh_known_hosts` to the same directory. Do this before you
rebuild the devcontainer. `h3xinfra-setup-ssh` reads both files from the same
directory. Before you connect, verify that the staged
`~/.ssh/h3xinfra_known_hosts` matches that copy. Without the pinned copy, a
fresh container accepts unknown host keys on the first contact. A move of the
private key alone does not keep the host-key pins.

If you reinstall a node, do these steps:

1. On the node console, show the fingerprint of the host key: `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.
2. Remove the old entry: `ssh-keygen -f ~/.ssh/h3xinfra_known_hosts -R <ansible_host>`.
3. Get the new key: `ssh-keyscan -t ed25519 <ansible_host> > /tmp/new_host_key`.
4. Show the fingerprint of the new key: `ssh-keygen -lf /tmp/new_host_key`.
5. If the two fingerprints are not the same, stop. Do not connect to the node.
6. Add the new key: `cat /tmp/new_host_key >> ~/.ssh/h3xinfra_known_hosts`.
7. If you keep a pinned copy, copy the updated file to `ssh_known_hosts` in that secrets directory.

Do not set `host_key_checking=False` to bypass this error. If you do, Ansible can send credentials to a host that is not your node.

### Recovering Older Node Images

The November 2026 audit recorded all eight nodes clean of the retired iTCO
modules-load file and Pi hugepage migration remnants. On each run, the normal
`00-prep` no longer removes that file or the Pi `hugepages=N` boot arguments.
It also no longer sets the Pi hugepage pool to zero. Because of that last
change, `00-prep` no longer fixes later Pi hugepage drift automatically.
`00-prep` still loads the hardware watchdog. The CPU C-state limits and the
separate capture-kernel zero-hugepage controls also remain active.

For an image from before May 2026, do one of these steps before you run the
current automation:

- Use a fresh supported installation.
- Review the
  [pre-retirement source](https://github.com/coderpunch/h3xinfra/blob/82e7d2d7ee9ec5a654fdc8e267ee92ea74038b4d/playbooks/00-prep/standup.yml).
  Do only the applicable retired cleanup steps from it.

When you select those steps, check the configuration and the runtime state of
the restored node. Do not replay the entire old prep playbook. This recovery
constraint does not mean that you must delete retained images or backups. The
installed amd64 Longhorn V2 sysctl files and hugepage pools still need their
separate attended cleanup. The retirement of the Pi migration tasks does not
clean that node state.

### Access to Cluster Nodes

```bash
ssh ansible@<node-ip-or-hostname>   # e.g. ssh ansible@node01.example.com
```

`00-prep` allows only key-based SSH logins through
`/etc/ssh/sshd_config.d/10-h3xinfra.conf`. Only `ansible_user` and the
accounts in `ssh_allow_users` (`group_vars/k3s_cluster/main.yml`) can sign
in. Root cannot sign in with SSH. TCP, agent, X11 and Unix socket forwarding
are off. Before the first run on a node, check that key login works for each
account that you use. Also keep console access.

### Connections That Stop After the TCP Handshake

Some internet gateways drop the packets of some source ports. A new
connection from such a port completes the TCP handshake or gets no SYN-ACK.
Then no data comes back, and the client waits until its timeout. The
connections before and after it work. Linux selects the local port of a new
connection from `net.ipv4.ip_local_port_range` (32768-60999). Thus, only a
small part of the connections fail.

To find the bad ports, open many new connections. Record the local port of
each connection that stops. Then make a test from each port of that list.

To stop the use of these ports, set `ip_local_reserved_ports` in
`group_vars/k3s_cluster/main.yml`. Use the format of the sysctl: port numbers
and ranges, with commas between them. Write the ports from the lowest to
the highest. Write adjacent ports as one range (a-b). Do not use spaces. The
kernel shows the value in this form. In a different form, each run of
`00-prep` reports a change. For example:

```yaml
ip_local_reserved_ports: "49152,51001-51020"
```

`00-prep` then sets `net.ipv4.ip_local_reserved_ports` on each node, now and
in `/etc/sysctl.conf`. The value also applies to IPv6 sockets. If the
inventory does not set the variable, or sets it to an empty value, `00-prep`
does not change the sysctl. To run only this task of `00-prep`, use its tag:

```bash
ansible-playbook playbooks/00-prep/standup.yml --tags reserved-ports
```

The sysctl applies to one network namespace. The value of `00-prep` applies
to the processes of the node: containerd (image pulls), K3s and apt. Each pod
has its own network namespace. A pod that opens many connections to the
internet must set the same value in `spec.securityContext.sysctls`.
Kubernetes accepts this sysctl as safe, and Pod Security `baseline` allows it.

A program can still bind a reserved port explicitly by its number. Thus, the
value does not stop a server that listens on one of these ports.

To remove the value, remove the variable. Then do these steps on each node.
`00-prep` does not do them:

1. Remove the line `net.ipv4.ip_local_reserved_ports` from `/etc/sysctl.conf`.
2. Clear the current value of the kernel:
   `sudo sysctl -w net.ipv4.ip_local_reserved_ports=""`. A reboot also
   clears it.

### Logs

```bash
# On a cluster node
sudo crictl logs <container-id>
sudo journalctl -u k3s

# Using kubectl
kubectl logs -n <namespace> <pod-name>
```

### Kubernetes Connection

To connect to the cluster, run this command. You can also add a namespace substring to change to a specific namespace:

```bash
kube-connect [namespace_substring]
```

Examples:
```bash
kube-connect                    # Connect to default namespace
kube-connect gateway           # Connect and switch to namespace containing 'gateway'
kube-connect keycloak          # Connect and switch to namespace containing 'keycloak'
```
