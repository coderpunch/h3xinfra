# Node and K3s conventions

## Repository structure

See the [directory table](README.md#project-structure) and
[operations guide](docs/operations.md). Keep one owner for each resource.

- Use `playbooks/00-prep` for the operating system and `playbooks/01-k3s`
  for the K3s installation. Use one Ansible fork. Keep restart checks
  and the installed K3s version on each node.
- Keep the cluster connection and maintenance utilities in
  `playbooks/99-utils`. Check the API endpoint before a cluster task.
  The connection utility can replace the local kubeconfig.
- Use `playbooks/10-keycloak/realm.yml` only for the separate
  [Keycloak realm plan](playbooks/10-keycloak/README.md).
- Keep platform releases, charts and workload configuration in their
  own deployment repository. Install a CNI before you use the separate
  CoreDNS playbook. Keep platform teardown out of the node reset.
- For a historical review, the [old conventions](https://github.com/coderpunch/h3xinfra/blob/ded2d60d24d473d9ea9a7c05154550cbee530734/CONVENTIONS.md)
  describe the former chart deployment. Never run the old stack
  against a cluster that has another deployment owner.

## Inventory structure

Use the [example inventory](inventory/README.md) as a model.
Keep node settings in the group or host for the affected nodes.
The controller uses a local host named `k8s` for Kubernetes tasks.
Keep private inventories and credentials outside the public repository.
Use a protected secret source and `no_log: true` on tasks with secrets.
Never print a password or pass it on the command line.

## Node Scheduling

Priority values influence eviction, but they do not define a complete eviction
order. Kubernetes also considers the usage relative to the resource requests.
See [pod selection for kubelet eviction](https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/#pod-selection-for-kubelet-eviction).

### Dedicated control-plane with the `CriticalAddonsOnly` taint

Control-plane nodes (K3s server + etcd) have the taint
`CriticalAddonsOnly=true:NoSchedule`. This taint keeps stateful
workloads off the nodes that hold the quorum. The results are:

- An application with a fault cannot cause an OOM of `kube-apiserver` /
  `etcd` / `kubelet` on a node whose loss affects the quorum.
- A reboot of a control-plane node affects only the control-plane
  availability. It does not affect the storage.
- Longhorn replicas, CNPG PostgreSQL data, *arr SQLite databases, and other
  stateful data are all on agent nodes.

### When to add `tolerations: [{operator: Exists}]`

A chart DaemonSet (or other workload) needs the universal toleration
**only if it must run on all nodes, also on tainted control-plane nodes**.
Check these examples in the platform configuration.

| Pattern | Tolerate `CriticalAddonsOnly`? | Why |
|---|---|---|
| CNI agent (Cilium) | yes | networking must be available on every node |
| Reboot daemon (kured) | yes | a node without a kured pod does not reboot automatically |
| Node-local CSI plugin (csi-driver-smb) | yes | mounts occur on the node where the pod runs |
| Longhorn manager / engine-image / csi-plugin DaemonSets | **no** (intentionally) | storage belongs with the workloads. Control-plane nodes do not hold storage. |
| Application workloads (Plex, *arr, qbittorrent, Keycloak, Mailu, …) | **no** | never run on a control-plane node |

In the `values.yaml` of a chart or in the `helm.values` of a playbook, use this form:

```yaml
tolerations:
- operator: Exists       # tolerate any taint — system DaemonSet pattern
```

If you set `tolerations` in the Helm values, your value **replaces** the
default tolerations of the chart. It does not add to them. The upstream
chart can already tolerate `node-role.kubernetes.io/control-plane` or
other taints. If it does, the universal toleration above includes all of
those tolerations.

### When NOT to add it

Do not add the universal toleration for ordinary applications. Ordinary
applications are single-replica or multi-replica workloads that are not
node-local. Without the toleration, the scheduler limits them to the agent
nodes. That is the purpose of the taint.

---

## Network architecture

Use [the cluster model](docs/architecture.md) and the address plan in
`inventory/production/group_vars/all/network.yml`. Replace the example
ranges. Keep Pod, Service, node and load balancer address ranges separate.
Verify routing, access controls and DNS for both IP families.

If you disable kube-proxy, verify that the CNI can reach a direct API
endpoint from every node first. An inventory value alone cannot verify
the network path. Test with a separate maintenance change and keep
console access available.

## Extension guidelines

1. Keep each play in the directory of the component that it changes.
   Use a separate entry point if a later bootstrap step is necessary.
   Check the order in `playbooks/stack-standup.yml`.
2. For each destructive teardown, import `99-utils/confirm-destroy.yml`
   first. Keep this import unconditional. Never set `confirm_destroy`
   in inventory.
3. Add a test in `playbooks/<layer>/tests/`. Include a failure case.
   Follow the [local checks](CONTRIBUTING.md#run-the-checks-locally).
   Use synthetic data. Keep tests independent of the cluster.
4. Document the prerequisites, scope, verification and recovery steps.
   Use the [style guide](docs/style/STYLE.md).
