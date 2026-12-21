# Packaged local storage

Both inventories disable the bundled `local-storage` component of K3s. On a
cluster that already runs, this change uninstalls the local-path provisioner
and its StorageClass. It is an attended change to the storage and the control
plane. Before you deploy `01-k3s`, complete the
[consumer checks, serial rollout and recovery procedure](LOCAL-STORAGE.md).
The `04-health` chart, the PSA labels and the explicit `GET /livez` grant and
check stay in place.

# K3s Install

A new node gets the inventory version (`k3s_version`). On each node that
has K3s, `standup.yml` reads `k3s --version` first. It gives that version
to the install roles. Only the upgrade Plans change the version.

- If the binary is absent but a service file or restart state exists,
  the run stops. An error or an unknown version format also stops the run.
  The install roles must find `k3s` at `/usr/local/bin/k3s`.
- Do not override `k3s_version` or `skip_download` on the command line.
  Do not set `airgap_dir` for a node that has K3s. The airgap role copies
  the binary directly.
- Keep the upgrade Plans idle during the run. After a Plan changes the
  binary, its checksum differs from the restart state. Thus, the next
  Ansible run can restart K3s at the same version.

`standup.yml` runs the roles of the pinned `k3s.orchestration` collection. It
uses the order of `playbooks/site.yml` in the collection:

1. `prereq`, `airgap` and `raspberrypi` on all nodes.
2. `k3s_server` on the control-plane nodes.
3. `k3s_agent` on the agent nodes.

These roles restart K3s on a node only if one of these is true:

- The K3s binary, the service file, the service environment file,
  `config.yaml` or `registries.yaml` changed after the last restart by the
  roles.
- The node does not have `/etc/rancher/k3s/k3s-ansible-restart.state`. The
  roles keep the checksums of the five files in this state file. A new node
  does not have the file. A node that an older collection installed does not
  have it before the first run with collection 1.3.0. Thus, that first run
  restarts K3s on each node.
- The node is an agent node, and the state file of the first control-plane
  node is different from the copy that the agent node keeps. This is the case
  after the first control-plane node restarted because its files changed. It
  is also the case if the roles cannot read that state file when they run on
  the agent node. For example, the file does not exist. Then the agent node
  restarts again in the first run in which the roles can read the file.

The kubelet files in `kubelet.conf.d` are not in the state file. When
`standup.yml` changes one of them on a node, it deletes the state file of
that node. Thus, the roles restart K3s on that node in the same run. To make
the next run restart K3s on a node, delete the state file on that node.

The run has these guards:

- The control-plane nodes go one at a time. If K3s runs on a
  control-plane node, a peer check runs before the role. In this check, the
  API server on each other control-plane node must answer `/readyz`. This is
  the peer check of `tasks/restart-k3s.yml`. In the role, each etcd node must
  be a voter (`EtcdIsVoter`) before the role completes. After the role, the
  play waits for the local `/readyz`.
- The agent nodes go one at a time.
- The first failure stops the run before the next node.
- Keep `--forks 1` (`ansible.cfg`) as a second guard.

The join check and the etcd voter check of the role count only the
control-plane nodes that the play started. Thus, a run with one node at a
time can also create a new HA cluster. There was no test of this procedure
here. The tests of the collection create a new HA cluster with all
control-plane nodes in one batch. `-e k3s_server_serial=0` puts all
control-plane nodes in one batch, as the default of `site.yml` does. To add a
control-plane node to a cluster that runs, limit the run to the new node
(`--limit <server>`).

The plays copy `site.yml` of collection 1.3.0. After the collection version
changes, compare the plays with the new `site.yml`. Compare the roles, the
order, `become`, `gather_facts` and `serial`. `site.yml` has the same
`k3s_server_serial` variable with the default `100%`. The default here is 1.

The server role writes `/etc/rancher/k3s/config.yaml` with mode 0644. This
file holds the join tokens. `apiserver-config.yml` runs after the install. It
sets the mode to 0600 without a restart. To deploy only this change, run
`apiserver-config.yml`. See
[Apiserver configuration and staged rollout](#apiserver-configuration-and-staged-rollout).

# etcd Snapshots

K3s makes an etcd snapshot on each control-plane node at the times of
`etcd-snapshot-schedule-cron` in `server_config_yaml`
(`group_vars/k3s_cluster`). It keeps 5 snapshots in
`/var/lib/rancher/k3s/server/db/snapshots`. The inventory sets 04:30 and
16:30 UTC:

```yaml
server_config_yaml: |
  etcd-snapshot-schedule-cron: "30 4,16 * * *"
```

- K3s uses the time zone of the node. The nodes use UTC.
- The K3s default is `0 */12 * * *` (00:00 and 12:00). The snapshot at 04:30
  is the restore point before the deploy hours (05:00-07:00 UTC). At 05:00,
  it is 30 minutes old. A snapshot at 00:00 is 5 hours old at 05:00.
- K3s reads the value only at start. The server role writes it to
  `/etc/rancher/k3s/config.yaml`. Thus, a change of the value restarts K3s
  on each control-plane node, one node at a time. Then the agent nodes also
  restart, one node at a time, because the state file of the first
  control-plane node changed (see [K3s Install](#k3s-install)). Run
  `standup.yml` with `--forks 1`.
- To make a snapshot by hand, use a name that starts with `on-demand-`:
  `k3s etcd-snapshot save --name on-demand-<reason>`. K3s adds the node name
  and a timestamp to the name. The off-node copy (a separate layer) copies
  only the snapshots whose names start with `etcd-snapshot-` (the scheduled
  snapshots) or `on-demand-`.

# Skip Files for Bundled Manifests

At each start, K3s writes its packaged manifests to
`/var/lib/rancher/k3s/server/manifests` on each control-plane node. Its deploy
controller applies them. When `<name>.yaml.skip` is in the same directory, K3s
does not apply `<name>.yaml`. A skip file does not remove or change the objects
that K3s applied before. See the
[K3s documentation on packaged components](https://docs.k3s.io/installation/packaged-components).

`bundled-manifests.yml` writes the skip files. The `k3s_skip_manifests`
inventory variable (`group_vars/k3s_cluster`) is the list of manifest names
without `.yaml`:

```yaml
k3s_skip_manifests:
  - gateway-api-crd
```

- The playbook writes an empty skip file for each name. It removes each other
  `*.yaml.skip` file in the directory. An empty list removes all skip files.
- Without the variable, the playbook changes nothing.
- A name has only `a-z`, `0-9` and `-`. Another name stops the playbook
  before it changes a node.
- `standup.yml` imports the playbook before the first play that can restart
  K3s. Thus, a new control-plane node has its skip files before its first
  start.
- The playbook does not restart K3s. To deploy only this change, run
  `bundled-manifests.yml`.

When you remove a name, K3s applies the manifest again at its next start.
While K3s runs, it applies the manifest only when the content differs from the
checksum in the `Addon` object of the manifest (`kube-system/<name>`). Remove a
name only after the K3s upgrade that makes the skip file unnecessary. Use a
separate run of `bundled-manifests.yml` for the removal. If `standup.yml`
removes the skip file, a restart of the old K3s release in the same run can
apply the manifest again before the upgrade.

# Recovery: cred/passwd newer than datastore

In this failure, K3s on a control-plane node stops at each start with this
message:

```text
level=fatal msg="/var/lib/rancher/k3s/server/cred/passwd newer than datastore and could cause a cluster outage. Remove the file(s) from disk and restart to be recreated from datastore."
```

K3s keeps a copy of the bootstrap files of the K3s server in the datastore.
These files include the cluster CAs, `cred/passwd` and other files. At start,
the K3s server compares its own files with that copy. It stops if one of its
files is newer and different. `cred/passwd` holds the server and agent
credentials. After a change of `token` or `agent-token`, each K3s server
writes the new credential to its own `cred/passwd` at start. But the
datastore copy keeps the old credential. The start after that fails.

The message tells you to remove `cred/passwd` and restart. Do not use this
step alone. K3s then restores the old copy from the datastore and writes the new
credential again. Then the next restart fails again.

This fix worked one time (K3s v1.37.2):

1. Choose one control-plane node where K3s runs and where K3s started after
   the token change. Do all steps on that node as root.
2. Take an etcd snapshot:
   `k3s etcd-snapshot save --name on-demand-pre-bootstrap-refresh-$(date -u +%Y%m%dT%H%M%SZ)`.
   The name starts with `on-demand-` because the off-node copy copies only
   the snapshots whose names start with `etcd-snapshot-` or `on-demand-`
   (see [etcd Snapshots](#etcd-snapshots)).
3. Send the K3s token rotation request one time, with the current password
   of the `server` user as the new token. The token does not change, and K3s
   saves its bootstrap files to the datastore again. These are the details of
   the request:
   - `PUT https://127.0.0.1:6443/v1-k3s/token`, with TLS verification against
     `/var/lib/rancher/k3s/server/tls/server-ca.crt`.
   - HTTP basic authentication: the user `server` and its password. The
     password is the first field of the `server` line in
     `/var/lib/rancher/k3s/server/cred/passwd`.
   - JSON body `{"newToken": "<the same password>"}`.
   - Expect HTTP 200. Do not repeat the request after an error or a timeout.
     Check the result. Keep the password out of the shell history and out of
     command-line arguments.

   The CLI form is `k3s token rotate`, with the current token as the old
   token and as the new token. It sends the same request and is probably
   equivalent. There was no test of this form here.
4. Start K3s on the failed control-plane node.
5. Do the check below.

Do this check after each change of `token` or `agent-token`, and after this
fix:

1. Restart K3s on one control-plane node two times.
2. After each start, look for `newer than datastore` in its K3s journal
   (`journalctl -u k3s --since <time of the restart>`).

The first restart writes `cred/passwd`. The second restart is the one that
fails. Only then restart K3s on the other control-plane nodes, or reboot
them.

# Local Kubelet Watchdog

`kubelet-watchdog.yml` installs a 30-second systemd timer on the cluster nodes.
The timer starts five minutes after boot. The watchdog ignores inactive
services. It also ignores the first 180 seconds after an agent starts.

These responses clear the failure counter:

- A successful local `10248/healthz` response.
- An HTTP 200/401/403 response from `10250/healthz`.

Each of the two probes has a wall-clock timeout of five seconds. On agent
nodes, three consecutive failed checks start recovery. The watchdog always
observes control-plane services and does not recover them. This is also true
if the command line has `--mode recover` by accident.

The watchdog sends SIGQUIT only to the original K3s agent main process. This
signal causes Go to dump goroutines into the service journal. The watchdog
then waits up to 20 seconds. If necessary, it then sends SIGKILL to that same
process. Linux pidfds and repeated systemd invocation checks prevent signals
to a replacement process. K3s must have `Restart=always` and
`KillMode=process`. Then systemd starts the main process again. The watchdog
never restarts the service. It never sends signals to the
containerd/container process group of the service.

Before the watchdog sends a signal, it saves the recovery attempt to its
state file. The limit is two attempts per hour, also across agent restarts or
node reboots. An invalid state or an error from a systemd query blocks
recovery. A drop-in for the journal rate limit of the unit sets a larger
allowance for Go dumps. The installation reloads systemd but does not restart
K3s. The live process can keep the previous journal allowance until its next
start. `systemctl show` verifies the loaded setting. It does not verify that
systemd published the setting to journald. On systemd 255, this result comes
from the
[unit execution preparation](https://github.com/systemd/systemd/blob/v255/src/core/unit.c#L5258-L5416)
and the [journald context refresh](https://github.com/systemd/systemd/blob/v255/src/journal/journald-context.c#L443-L503).
Thus, journald can still rate-limit the first recovery dump.

To deploy only the watchdog, use the usual inventory and vault configuration.
Run these commands from the repository root:

```sh
ansible-playbook playbooks/01-k3s/kubelet-watchdog.yml
python3 -m unittest discover -s playbooks/01-k3s/tests -v
```

For an observation-only rollout, set `kubelet_watchdog_mode: observe` in the
inventory or pass `-e kubelet_watchdog_mode=observe`. Agent nodes use
`recover` by default. Control-plane nodes always use `observe`.

To check the timer, the journal and the state on a node, run these commands:

```sh
systemctl status k3s-kubelet-watchdog.timer
journalctl -u k3s-kubelet-watchdog.service -u k3s-agent.service --since -1h
cat /var/lib/k3s-kubelet-watchdog/state.json
```

The watchdog writes metrics atomically to
`/var/lib/node_exporter/textfile_collector/k3s_kubelet_watchdog.prom`. Node
exporter must mount that directory of the node and enable its textfile
collector. `healthy` is `1` for a passed check, `0` for failed probes, and
`-1` if the watchdog skips the check. Use Prometheus for recovery
notifications and for alerts about blocked recovery.

To disable recovery for maintenance, stop the timer and any in-flight check.
Use this command:
`systemctl stop k3s-kubelet-watchdog.timer k3s-kubelet-watchdog.service`.

The watchdog never starts a stopped K3s service. Keep the state during
maintenance to keep the recovery budget intact. This watchdog does not fence
storage. It also does not prove that API heartbeats and workload
reconciliation advance.

# Stop Switch and Manual Sync

`server-scripts.yml` installs three scripts in `/usr/local/sbin` on each
control-plane node (owner root, mode 0755). `standup.yml` imports it. To
install only the scripts, run `server-scripts.yml` alone. It does not restart
K3s. The scripts use the local `k3s kubectl` with the K3s admin credential.
Thus, they need only the API server. They do not need Keycloak, the Gateway,
MetalLB, Argo CD or CI. Run them as root, also from a phone:

```sh
ssh ansible@<control-plane node> sudo h3x-freeze "reason"
```

| Script | Effect |
| --- | --- |
| `h3x-freeze "reason"` | Scales the Argo CD application controller and the system-upgrade-controller to 0. Locks kured with the holder `manual` when no node holds the lock. Prints the node upgrade Jobs and the cordoned nodes. Writes the reason to the journal (`journalctl -t h3x-freeze`). |
| `h3x-unfreeze` | Scales the two controllers back to 1. Removes the kured lock only when its holder is `manual`. Prints the cordoned nodes. |
| `h3x-sync <application>` | Starts a sync of one Argo CD Application. It writes the sync operation into the Application, with prune on and the `syncOptions` of the Application. It stops when an operation is in work. |

- The scripts have no `set -e`. Each step runs also when the step before it
  fails, for example when a chart renames the StatefulSet. A failed step
  prints a line that starts with `ERROR:`. The exit code is then 1.
- `h3x-freeze` never overwrites the kured lock of a node. kured uncordons a
  node after its reboot only when the node still holds the lock. When a node
  holds the lock, the exit code is 1. Run `h3x-freeze` again when that node
  is back. A manual lock has no TTL and does not expire.
- The system-upgrade-controller uncordons a node after the upgrade Job of the
  node. When the controller is at 0, a node can stay cordoned. Uncordon a
  node by hand only when no Job and no reboot is in work on it.
- `h3x-freeze` does not stop unattended-upgrades (packages only, no reboot).
  It does not stop Renovate merges (they change only Git).
- Until the cluster has the system-upgrade-controller, `h3x-freeze` and
  `h3x-unfreeze` print an error for it.

To test the scripts without a cluster, run the unit tests of this layer:
`python3 -m unittest discover -s playbooks/01-k3s/tests -v`.

# Hardening Options

These inventory variables control the hardening options of this layer. Each
option is off if the inventory does not set its variable.

| Variable | Effect |
| --- | --- |
| `apiserver_audit.enabled` | On each control-plane node, `apiserver-config.yml` writes an audit policy and an audit log. It restarts K3s on one control-plane node at a time and waits for `/readyz`. |
| `kubelet_protect_kernel_defaults` | The kubelet stops at start if a kernel tunable is different from the kubelet value. `standup.yml` sets and checks the six values first. |
| `kubelet_seccomp_default` | Containers without a seccomp profile get the runtime default profile. |
| `kubelet_allowed_unsafe_sysctls` | A list of exact sysctl names that pods on the node can set in their own namespaces (`spec.securityContext.sysctls`). See [Unsafe Sysctls](#unsafe-sysctls). |
| `secrets-encryption: true` in `server_config_yaml` | K3s encrypts Secrets in the datastore. |

Enable `kubelet_seccomp_default` on one node first. Then recreate the pods on
that node. Make sure that they start. A workload that needs a blocked syscall
fails.

To enable secrets encryption on a cluster that already runs, follow
"Enable Secrets Encryption on an Existing Cluster" in the
[K3s secrets-encrypt documentation](https://docs.k3s.io/cli/secrets-encrypt).
Before you deploy the changed `server_config_yaml`, run
`k3s secrets-encrypt enable` on the first control-plane node. If you do not,
`standup.yml` stops before it restarts the K3s servers. `standup.yml` also
stops if it cannot read the encryption status on the first control-plane
node, for example if K3s does not run.

The audit log stays on each control-plane node. A root user on that node can
change it. To keep a copy that is safe from changes, send the log to a
central log store.

# Apiserver configuration and staged rollout

`apiserver-config.yml` replaces the separate OIDC, admission and audit plays.
It works on one control-plane node at a time. On each node, it reconciles
**all three** feature settings from the selected inventory. Then it does a
maximum of one plain K3s restart and one wait for the local `/readyz`. After
that, it goes to the next node. It does not need a Ready node or a CNI.

Use the complete production inventory, also if you change only OIDC. If the
PSA or audit settings are absent or false, the playbook disables these
features.

The disable behavior stays the same as before:

- If OIDC is disabled, both authentication files stay in place. A change of
  its inventory flag to disabled is not a procedure to remove OIDC.
- If PSA is disabled, the playbook removes its drop-in before its
  AdmissionConfiguration.
- If audit is disabled, the playbook removes only its drop-in. The audit
  policy and the logs stay.

File contents, paths, root ownership, `0600` file modes, `0700` directories
and audit rotation settings are unchanged. Directory-only fixes do not
restart K3s. The collection writes `config.yaml` with mode 0644. The fix to
mode 0600 also does not restart K3s. The audit-policy source stays the same
byte-for-byte, on purpose.

If the inventory has a viewer token, the OIDC smoke test still runs. It runs
after readiness on each control-plane node where the OIDC files changed. The
test expects `get pods` allowed and `create pods` denied. `no_log` hides its
command and its results.

Before you deploy this refactor, save the current configuration and the
current K3s start times. Then do the checks below. In the commands, use your
inventory path and your first control-plane node. From a private checkout,
put `h3xinfra/` before the playbook path.

```bash
ansible-playbook -i /path/to/inventory playbooks/01-k3s/apiserver-config.yml --check --forks 1
ansible-playbook -i /path/to/inventory playbooks/01-k3s/apiserver-config.yml --limit first-server --forks 1
ansible-playbook -i /path/to/inventory playbooks/01-k3s/apiserver-config.yml --forks 1
```

Review each step before you continue. If the live configuration is
unchanged, expect no file changes and no restarts. Investigate each
difference. Do not assume that a render comparison proves the live state.

On the first control-plane node, verify the unchanged start times, the
readiness and the real OIDC access. Do this before you go on to all
control-plane nodes. After the run on all control-plane nodes, verify the
same items on each control-plane node. Do this before you declare the
rollout complete.

`--check` predicts file and service changes. It skips the readiness and
token commands. Thus, it does not prove operational health. These checks
gate the deployment. A merge of the source does not deploy it.

A failed write, restart, readiness check or smoke test stops the serial play.
Earlier writes can leave staged files on the node. Stop. Before you try
again, compare or restore those files. An unchanged staged file does not
cause another restart or OIDC smoke test by itself.

To recover, do these steps:

1. Restore the previous contents and modes of each changed file.
2. Restart only the affected K3s server.
3. Before you go to the next node, verify the readiness and the OIDC access.

For a deliberate rollback of a feature, remove the OIDC drop-in before its
authentication file. For PSA and audit, you can use their disable settings
above. Keep the audit logs during recovery.

# Pod Security Admission

`apiserver-config.yml` sets the cluster-wide Pod Security Admission
defaults. It writes an `AdmissionConfiguration` to
`/etc/rancher/k3s/pod-security-admission.yaml` and a
`config.yaml.d/20-pod-security.yaml` drop-in on each control-plane node. Then
it restarts K3s on one control-plane node at a time and waits for `/readyz`.
The `apiserver_pod_security` inventory variable controls the play. If
`enabled` is `false` or absent, the play removes both files.

The defaults apply only to namespaces that have no
`pod-security.kubernetes.io/*` labels. Namespaces in `exemptions.namespaces`
skip all checks. By default, this list has `kube-system`. Kubernetes also
writes no audit annotations and shows no warnings for pods in an exempt
namespace.

Each layer playbook labels its own namespace. It sets `audit` and `warn` to
`restricted`. It sets `enforce` to the strictest level that the pods of the
namespace pass:

| Namespace variable | `enforce` | Reason |
| --- | --- | --- |
| `cilium.namespace` | `privileged` | hostNetwork, hostPath, host ports, a privileged init container, NET_ADMIN/SYS_ADMIN |
| `cilium-secrets` | `restricted` | No pods run in this namespace. The Cilium chart creates it and sets the labels (`secretsNamespaceLabels` in `02-cilium/cilium-values.yaml`). |
| `metallb.namespace` | `privileged` | L2 speaker: hostNetwork, NET_RAW |
| `certmanager.namespace` | `restricted` | All pods pass `restricted`. |
| `externaldns.namespace` | `restricted` | All pods pass `restricted`. |
| `gateway.namespace` | `restricted` by default | Review the controller, the certgen hook and the generated proxy Pods through the [attended Gateway PSA gate](../07-gateway/README.md#attended-deployment-gate). |
| `longhorn.namespace` | `privileged` | Privileged containers, hostPath `/dev`, `/proc`, `/var/lib/longhorn` |
| `argocd.namespace` | `restricted` | All pods pass `restricted`. |
| `keycloak.namespace` | `privileged` (opt-in `baseline`) | The operators generate the Keycloak and PostgreSQL pods. |
| `kured.namespace` | `privileged` | Privileged container, hostPID |
| `mailu.namespace` | `baseline` | The containers do not set the `restricted` fields. |
| `default`, `kube-public`, `kube-node-lease` | `restricted` | No pods run in these namespaces. `04-health` sets the labels. |

The Cilium, MetalLB, Longhorn and kured namespaces always use the
`privileged` level. To change the `enforce` level of another namespace, set
`<service>.pod_security_enforce` in the inventory. For
`default`, `kube-public` and `kube-node-lease`, use
`health.pod_security_enforce`.

`kubectl debug node/<node>` creates a pod with access to the node in the
current namespace. The `restricted` level in `default` rejects this pod. Add
`-n kube-system` to the command.

The labels and the defaults use the `latest` policy version. A K3s update can
add new Pod Security checks. Then Kubernetes can reject new pods in an
enforced namespace. Before you update K3s, read the Pod Security Standards
changes in the Kubernetes release notes.

The restricted default of the gateway namespace takes effect only after
deployment. Before you change the live namespace, follow its
[attended admission and rollout checks](../07-gateway/README.md). A merge of
the source does not make the enforcement live.

To make an opt-in level active, do these steps:

1. Make sure that you deployed the layer and that its pods run.
2. Run a server-side dry run of the new label:

   ```sh
   kubectl label --dry-run=server --overwrite namespace keycloak \
     pod-security.kubernetes.io/enforce=baseline
   ```

3. If the command shows a warning for a pod, fix the pod before you continue.
4. Set `keycloak.pod_security_enforce: baseline` in the inventory.
5. Run the layer playbook again.

The warnings show only the pods that exist at that time. A controller can
create other pods later, for example during an update.

Do not set `defaults.enforce` higher than `privileged` until each namespace
has its labels. If you do, a namespace without labels gets the stricter
level. Then Kubernetes rejects new privileged pods in that namespace, for
example after a node drain.

# Containerd Registry Configuration

`registries.yml` writes `/etc/rancher/k3s/registries.yaml` on each
control-plane node and each agent node. The file holds registry mirrors and
registry credentials for containerd. `standup.yml` imports `registries.yml`
before the K3s install. Thus, a new node reads the file at its first start.
The schema is in the
[K3s private registry documentation](https://docs.k3s.io/installation/private-registry).

The `k3s_registries` inventory variable (`group_vars/k3s_cluster`) controls the
playbook. If the variable is absent or empty, the playbook changes nothing. A
file that is already on a node stays as it is.

| Key | Effect |
| --- | --- |
| `state` | `present` (default) writes the file. `absent` deletes it. |
| `mirrors` | The `mirrors` section of the file. Each registry takes `endpoint` (a list of URLs) and `rewrite`. |
| `configs` | The `configs` section of the file. Each registry takes `auth` (`username` and `password`, or `auth`, or `identity_token`) and `tls` (`ca_file`, `cert_file`, `key_file`, `insecure_skip_verify`). |

The playbook checks the variable on all nodes before it changes a node. It
stops in these cases:

- A key is unknown.
- `auth` has an empty username or password.
- The inventory also sets `registries_config_yaml`.

K3s ignores unknown keys. Without this check, a typo can remove a credential
without an error.

`registries_config_yaml` is the k3s.orchestration variable for the same file.
With it, the collection writes the file with mode 0644 and does not restart
K3s. Do not use it.

This example gives each node a pull credential for GHCR:

```yaml
k3s_registries:
  configs:
    ghcr.io:
      auth:
        username: example-user
        password: "{{ vault_k3s_registry_ghcr_token }}"
```

A `configs` entry without a `mirrors` entry is enough. K3s v1.37 puts the
credential into the containerd configuration that it generates
(`registry.configs."ghcr.io".auth`). It also writes a `hosts.toml` for
`ghcr.io` with the default endpoint `https://ghcr.io/v2`. Pulls by the kubelet
use the credential. `k3s ctr image pull` does not use it. To test a pull on a
node, use `k3s crictl pull`. Containerd 2.x logs that `configs` is deprecated.
K3s v1.37 still generates it.

## Restarts

K3s reads `registries.yaml` only when it starts. The playbook does these steps:

1. It checks `k3s_registries` on all nodes.
2. It works on the control-plane nodes one at a time. Then it works on the
   agent nodes one at a time.
3. On each node, it writes or deletes the file.
4. It reads the state of the K3s service: `k3s` on control-plane nodes,
   `k3s-agent` on agent nodes. If the service is `inactive`, the playbook
   does not start it. If the service has a state other than `active` or
   `inactive`, the playbook stops. Examples are `failed` and `activating`. In
   this case, fix the problem on the node before you run the playbook again.
5. It restarts K3s only if one of these is true:
   - The file changed in this run.
   - The file is newer than the K3s process that runs.
   - `state` is `absent` and the containerd configuration that K3s generated
     still holds a registry credential.

   The last two cases cover an earlier run that stopped before the restart.
6. Before a K3s server restarts, the API server on each other control-plane
   node must answer `/readyz`. Also, each etcd node must be Ready and not
   cordoned. The K3s API server uses only its local etcd member. Thus,
   `/readyz` proves that the member serves with quorum. Then one restart
   never costs etcd its quorum.
7. Before K3s restarts on a node, kured must not hold its reboot lock. This
   lock is the `weave.works/kured-node-lock` annotation on the kured
   DaemonSet.
8. The restart fails after 600 seconds. The K3s units have no start timeout
   of their own.
9. After a restart, the playbook waits for `/readyz` on a control-plane node.
   On each node, it waits for the kubelet `healthz`. Then it waits for the
   node Ready condition with a heartbeat that is later than the start of the
   new K3s process. An old Ready status from before the restart does not
   count. The node name is the output of `hostname`.
10. The first failure stops the playbook before the next node.

Two shared task files contain the service state check and the guarded
restart (steps 4 and 6 to 10). These files are `tasks/k3s-service-state.yml`
and `tasks/restart-k3s.yml`. `kubelet-sysctls.yml` uses the same files.

The K3s unit uses `KillMode=process`. Thus, the containers continue to run
during the restart. The kubelet watchdog ignores the first 180 seconds after
an agent starts.

To deploy a change without the rest of the layer, run this command from the
repository root:

```sh
ansible-playbook playbooks/01-k3s/registries.yml
```

`--check` shows the nodes that a real run restarts. `--diff` does not show
the file content, because the task that writes the file uses `no_log` and
`diff: false`.

The state file of the K3s install has the checksum of `registries.yaml`
(see [K3s Install](#k3s-install)). Thus, after a change of the file, the
install in `standup.yml` restarts K3s one more time on each node where the
file changed.

## Credential Rotation

1. Create the new credential. The old credential must stay valid.
2. Replace the vault value, for example:
   `ansible-vault encrypt_string --stdin-name vault_k3s_registry_ghcr_token`.
3. Run `ansible-playbook playbooks/01-k3s/registries.yml`. Every node restarts
   K3s, one node at a time.
4. Pull a private image on one node with `k3s crictl pull`, or recreate a pod
   that uses a private image.
5. Revoke the old credential.

## Removal

1. Set `k3s_registries: {state: absent}`.
2. Run `ansible-playbook playbooks/01-k3s/registries.yml`. It deletes the file
   and restarts K3s on each node, one node at a time.
3. If the run stops early, fix the cause before you run the playbook again.
   A node without the file still restarts K3s if its generated containerd
   configuration holds a registry credential.
4. After the run completes, remove the variable.

If you only remove the variable, the file stays on the nodes.

## Security

- The credential is on the disk of each node. `registries.yaml` belongs to
  root and has mode 0600. K3s also copies the credential into
  `/var/lib/rancher/k3s/agent/etc/containerd/config.toml`. K3s writes that
  file with mode 0644. But its parent directory `/var/lib/rancher/k3s/agent`
  has mode 0700. Only root on the node can read it. Do not loosen the modes
  of these directories.
- A node credential applies to all pods. Any pod on any node can pull each
  image that the credential can read, without an image pull Secret.
  Kubernetes cannot limit a node credential to a namespace.
- An image that a node pulled stays in its image cache. With
  `imagePullPolicy: IfNotPresent`, other pods on that node use it without a
  credential check.
- Give the credential read access only. A GitHub classic token with
  `read:packages` can read every package that its account can read.
- Keep the credential in Ansible Vault. Do not put it in the plain inventory.

# Unsafe Sysctls

A pod can set a sysctl in its own namespaces with
`spec.securityContext.sysctls`. The kubelet allows a small set of safe
sysctls by default. Each other namespaced sysctl must be on the kubelet
allowlist (`allowedUnsafeSysctls`) of the node where the pod runs.

`kubelet-sysctls.yml` writes the allowlist to
`/var/lib/rancher/k3s/agent/etc/kubelet.conf.d/99-unsafe-sysctls.conf`. The
`kubelet_allowed_unsafe_sysctls` inventory variable sets it per host or
group. The default is an empty list. With an empty list, the playbook
removes the file. `standup.yml` writes the same file before the K3s install.
Thus, a new node loads it at its first start.

```yaml
# host_vars of each node where the WireGuard pod can run
kubelet_allowed_unsafe_sysctls:
  - net.ipv4.conf.all.src_valid_mark
```

Rules:

- Each entry is one exact name with dots, for example
  `net.ipv4.conf.all.src_valid_mark`. The playbook refuses patterns, for
  example `net.ipv4.*`. A pattern allows each pod on the node to change
  each sysctl that matches it in its namespace.
- The playbook accepts only the sysctls that the kubelet can allow per pod:
  - `net.*`
  - `fs.mqueue.*`
  - `kernel.sem`
  - `kernel.shmall`
  - `kernel.shmmax`
  - `kernel.shmmni`
  - `kernel.shm_rmid_forced`
  - `kernel.msgmax`
  - `kernel.msgmnb`
  - `kernel.msgmni`

  With any other name, the kubelet does not start. The playbook checks the
  list on all nodes before it changes a node.
- Do not also set the kubelet flag `allowed-unsafe-sysctls`. This flag can
  be in `server_config_yaml`, `agent_config_yaml`, `extra_server_args` or
  `extra_agent_args`. The flag replaces the file. The playbook then fails
  after the restart, because the live kubelet does not have the inventory
  list.
- The kubelet replaces a list from an earlier file. It does not add to that
  list. K3s puts `net.ipv4.ip_forward` and `net.ipv6.conf.all.forwarding`
  into its own `00-k3s-defaults.conf` if its servicelb can run on the node.
  This is always true on agent nodes. This repository disables servicelb.
  Thus, nothing needs these two sysctls. If you use servicelb, add both
  names to the list.

The kubelet reads the file only when K3s starts. The playbook reads the
allowlist of the live kubelet (`/configz`). It restarts K3s only on a node
where this allowlist differs from the inventory. With an empty list, the
playbook compares the allowlist with the K3s defaults. This also covers an
earlier run that stopped before the restart. The restart uses the same
guards as `registries.yml`:

- Control-plane nodes first, then agent nodes.
- One node at a time.
- Peer `/readyz`.
- etcd nodes Ready and not cordoned.
- No kured lock.
- Readiness waits.

After the restart, the playbook checks that the live kubelet has the new
list.

```sh
ansible-playbook playbooks/01-k3s/kubelet-sysctls.yml
```

`--check` shows the nodes that a real run restarts.

## Rollout Order

The kubelet checks the sysctls of a pod after the scheduler places it. If
the allowlist of the node does not have the sysctl, the pod fails with the
reason `SysctlForbidden`. The pod does not start. The scheduler does not try
another node. Thus, use this order:

1. Add the sysctl to `kubelet_allowed_unsafe_sysctls` on each node where the
   pod can run. The `nodeSelector`, the affinity and the tolerations of the
   pod tell where it can run.
2. Run `kubelet-sysctls.yml`.
3. Deploy the workload with the sysctl in `spec.securityContext.sysctls`.
   The namespace must also admit it. Pod Security `baseline` and
   `restricted` reject unsafe sysctls. Thus, the namespace needs
   `privileged`.
4. If the workload needed a node-wide setting before, remove it. For
   `src_valid_mark`, run `00-prep`.

To remove a sysctl, do the steps in reverse. Remove it from the workload
first. Then remove it from the list.

## WireGuard and src_valid_mark

`wg-quick` needs `net.ipv4.conf.all.src_valid_mark=1` for its fwmark
routing. Do not set it on the node. `00-prep` keeps it at `0`. With `1` on
the node, the reverse-path check of the kernel uses the fwmark of Cilium's
transparent DNS proxy (TPROXY, mark `0x200`). It finds the local route of
Cilium's policy routing table for the pod address. Then it drops the
redirected query as a martian source. Each pod with a DNS-aware network
policy (`toFQDNs`) then waits 5 seconds per name, because IPv4 DNS never
answers. IPv6 has no such check.

Set the sysctl in the pod instead (`spec.securityContext.sysctls`). Also add
it to `kubelet_allowed_unsafe_sysctls`. `wg-quick` does not write the sysctl
if its value is already `1`. Thus, the WireGuard container needs no
privileges for it.

# Kata Containers for CI Pods

`kata-ci.yml` prepares the node for Kata Containers. It adds the
`kata-ci` handler to containerd. The `kata` Plan of the
system-upgrade-controller updates the release. The separate playbook
`kata-ci-labels.yml` sets the node label `h3xinfra.io/kata-ci=true`.
This layer does not create the Plan, the RuntimeClass or the pods.

A pod with a RuntimeClass for the handler `kata-ci` runs in its own QEMU
virtual machine. The runtime is for CI runner pods. A privileged container
in such a pod, for example `dockerd`, gets root access only in its virtual
machine.

A Kata pod gets to a Service only through the per-packet LB of Cilium.
`playbooks/02-cilium` limits socket LB to the host network namespace for this
reason. See
[Socket LB and Pods](../02-cilium/KUBE-PROXY-REPLACEMENT.md#socket-lb-and-pods).

Set `kata_ci_enabled: true` in the `host_vars` of each node that needs the
runtime. The default is `false`. With `false`, the playbook removes the
containerd drop-in.

## Installation Steps

On a node with `kata_ci_enabled: true`, the playbook does these steps.

1. It checks that the node is `x86_64` and has `/dev/kvm`. If K3s runs, it
   also checks that containerd has version 2.3 or later.
2. It installs `curl` and `zstd`. It prepares `/opt/kata-releases`.
3. It writes `/etc/h3xinfra/kata-ci-hardening.toml` and
   `/usr/local/sbin/h3x-kata-install`. It does not run the script.
4. It loads the kernel modules `vhost_vsock` and `vhost_net`. It also writes
   them to `/etc/modules-load.d`. Thus, the node loads them at each boot.
5. It writes the containerd drop-in
   `/var/lib/rancher/k3s/agent/etc/containerd/config-v3.toml.d/50-kata-ci.toml`.
   K3s does not create the directory `config-v3.toml.d`, so the playbook
   creates it first.

K3s v1.37 writes an `imports` line for `config-v3.toml.d/*.toml` into the
containerd configuration that it generates. containerd merges the tables of
an imported file into that configuration. The `runc` runtime stays. The
drop-in sets these values for the `kata-ci` runtime:

| Key | Value | Effect |
| --- | --- | --- |
| `runtime_type` | `io.containerd.kata.v2` | The shim API of Kata. |
| `runtime_path` | `/opt/kata/runtime-rs/bin/containerd-shim-kata-v2` | containerd starts this shim. It does not look for a shim in `PATH`. |
| `privileged_without_host_devices` | `true` | A privileged container gets no devices of the node. |
| `pod_annotations`, `container_annotations` | `[]` | containerd sends no pod annotations and no container annotations to the shim. |
| `options.ConfigPath` | `/opt/kata/share/defaults/kata-containers/runtime-rs/configuration-qemu-runtime-rs.toml` | The shim uses QEMU. |

The drop-in has `version = 3`. containerd reads an imported file without a
version as a version 1 file.

## Kata Releases

The Plan runs `/usr/local/sbin/h3x-kata-install <version> <sha256>` as root
on each selected node. It supplies the version and the SHA-256 of
`kata-static-<version>-amd64.tar.zst`. The version must have the form
`<major>.<minor>.<patch>`. The SHA-256 must have 64 lowercase hexadecimal
characters.

For a new release the script checks for 10 GiB of free space. It downloads
the release from GitHub and checks the SHA-256 before extraction. It
checks the shim, QEMU, `virtiofsd`, the QEMU configuration, the guest kernel
and the guest image. It writes the [Kata settings](#kata-settings) before
it moves the release to `/opt/kata-releases/<version>`.

For a release that exists, the script checks the six files and compares
the hardening file. It rejects extra TOML files in `config.d`. It does not
download the archive, verify its SHA-256 again or change the release.
The script sets the symlink `/opt/kata` to the release in one step.
It does not restart K3s. For rollback, set the Plan to the previous
release. Keep the old release while a pod uses it.

On a new node, install the first release before you add the label.
The Plan and the RuntimeClass select nodes with the same label.
A node with no label gets no Plan Job. Use the approved version and
checksum for the cluster. This example uses the release of Kata 4.4.0.

```sh
sudo /usr/local/sbin/h3x-kata-install 4.4.0 ccbc0cbc591089d0c57012b78da64b23ef43e0bac0f869dc7bfebe8588c33986
readlink /opt/kata
```

The result must be `/opt/kata-releases/4.4.0`.

## Kata Settings

The shim reads `configuration-qemu-runtime-rs.toml` at each pod start. It
merges the files of the `config.d` directory next to that file into it. The
shim resolves the symlinks in the path first. Thus, the script writes the
drop-in to
`/opt/kata-releases/<version>/share/defaults/kata-containers/runtime-rs/config.d/50-h3xinfra-kata-ci.toml`.
Each release gets its own copy before `/opt/kata` points to it. If you
change the hardening file, check each old copy before rollback. The
script stops if the files differ.

| Key | Value | Effect |
| --- | --- | --- |
| `enable_annotations` | `[]` | Pod annotations cannot change the virtual machine. The release default allows `kernel_params`, `default_vcpus` and `default_memory`. |
| `valid_hypervisor_paths`, `valid_virtio_fs_daemon_paths` | `/opt/kata/bin/qemu-system-x86_64`, `/opt/kata/libexec/virtiofsd` | The shim starts only the QEMU and the `virtiofsd` of the release. |
| `seccomp_sandbox` | `on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny` | The seccomp filter of QEMU blocks deprecated system calls (`obsolete`), privilege changes (`elevateprivileges`), new processes (`spawn`) and resource control calls (`resourcecontrol`). |
| `cpu_features` | `pmu=off,vmx=off` | The guest gets no performance counters and no nested virtualization. |
| `debug_console_enabled` | `false` | The guest has no debug console. |
| `emptydir_mode` | `block-plain` | An `emptyDir` volume is a sparse disk image on the node and an ext4 file system in the guest. Thus, `dockerd` can use overlayfs on `/var/lib/docker`. |
| `rootless` | `false` | QEMU runs as root. |

With `rootless = true`, QEMU runs as a temporary user without privileges.
The Kata documentation says that a block device fails if that user cannot
open it. There was no test of `rootless` with privileged containers and
`block-plain` volumes. Thus, `rootless` stays off. The seccomp filter is then
the main limit on a QEMU process that an attacker controls. Test `rootless`
on one node before you change it.

## Restarts and Checks

containerd reads its drop-in only when K3s starts. The playbook reads the
`kata-ci` runtime of the containerd that runs (`k3s crictl info`). It
restarts K3s only if that runtime differs from the runtime that the node must
have. This covers these cases:

- The drop-in is new or changed.
- The playbook removed the drop-in.
- An earlier run stopped before the restart.

The restart uses the shared task files `tasks/k3s-service-state.yml` and
`tasks/restart-k3s.yml`. See [Restarts](#restarts) for their guards. The
playbook works on the control-plane nodes first and then on the agent nodes,
one node at a time. It never starts a stopped K3s.

After the restart, the playbook checks these items:

- The containerd configuration that K3s generated imports
  `config-v3.toml.d/*.toml`. A template `config-v3.toml.tmpl` can remove this
  line.
- The containerd that runs has the `kata-ci` runtime with the values of the
  drop-in. On the other nodes, it has no `kata-ci` runtime.

`standup.yml` imports `kata-ci.yml` before the K3s install, as it imports
`registries.yml`. A new node thus has the drop-in at the first start of K3s.
After the install, a new cluster has no CNI. Then a node cannot become Ready
after a restart. To deploy only this change, run this command from the root
of the repository:

```sh
ansible-playbook playbooks/01-k3s/kata-ci.yml --forks 1
```

`--check` shows the nodes that a real run restarts.

## Kata Node Label

Use `kata-ci-labels.yml` only after the previous tool releases the label.
Keep the upgrade Plans idle during the change. The first server must
have access to the Kubernetes API. The node name must be the short
name of its inventory host.

1. Set `kata_ci_enabled: true` for the host. Run `kata-ci.yml` on this host.
2. Wait for K3s and the CNI. Check that the node is Ready.
3. Check the [Kata release](#kata-releases) on the node. Install the first
   release if necessary.
4. Set `host` to the inventory name of the node. Check the proposed change.

   ```sh
   ansible-playbook playbooks/01-k3s/kata-ci-labels.yml --limit "${host:?}" --forks 1 --check
   ```

5. If the check passes, set the label. Check the list of nodes.

   ```sh
   ansible-playbook playbooks/01-k3s/kata-ci-labels.yml --limit "${host:?}" --forks 1
   kubectl get nodes -l h3xinfra.io/kata-ci=true
   ```

6. Start a test pod with the `kata-ci` RuntimeClass on this node.
   Check that the pod starts before you enable Kata on the next node.

The playbook checks the boot ID, KVM, the release files, the hardening
file and the containerd handler. It keeps a correct label. If the Node
changes before the write, repeat the check before you try again.

## Kata Removal

1. Set `kata_ci_enabled: false` for this host. Keep the variable until
   you remove the label. Do not run `kata-ci.yml` or `standup.yml` yet.
2. Repeat steps 4 and 5 of [Kata Node Label](#kata-node-label).
   Check that the node is absent from the list.
3. Wait for the last Kata pod and the last Plan Job on this node to stop.
4. Remove the runtime. The playbook removes the drop-in and restarts K3s.

   ```sh
   ansible-playbook playbooks/01-k3s/kata-ci.yml --limit "${host:?}" --forks 1
   ```

The playbook removes the drop-in before it checks the K3s service. Thus, the
removal also works if the drop-in stops K3s. In that case, the playbook stops
at the service check. systemd starts K3s again without the drop-in. If K3s
shows `failed`, start it with `systemctl restart k3s-agent` (`k3s` on a
control-plane node). Then run the playbook again.

The playbook keeps the script, the hardening file, `/opt/kata`,
`/opt/kata-releases` and the module files in `/etc/modules-load.d`.
Without the containerd drop-in, containerd does not use them.
To remove them, delete them by hand.

## Upstream Facts

The playbook depends on these facts of Kata 4.4.0 and K3s v1.37.2. Check them
again after an update of Kata or K3s:

- The archive `kata-static-<version>-amd64.tar.zst` contains `./opt/kata/`.
  The runtime-rs shim is `runtime-rs/bin/containerd-shim-kata-v2` in it.
- The shim reads `config.d` next to the real path of its configuration file
  (`src/libs/kata-types/src/config/drop_in.rs`).
- The shim takes the configuration path from `options.ConfigPath`
  (`src/runtime-rs/crates/runtimes/common/src/config.rs`).
- K3s imports `config-v3.toml.d/*.toml` from the containerd configuration
  directory (`pkg/agent/templates/templates.go`).
