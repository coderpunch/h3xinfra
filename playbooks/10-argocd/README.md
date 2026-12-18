# 10-argocd

Ansible owns the `h3xinfra-argocd-main` release of the upstream
[`argo-cd` chart](https://github.com/argoproj/argo-helm/tree/main/charts/argo-cd).
The chart version is in `chart_versions.argocd`, and Renovate tracks it.
The Redis tag is in `image_versions.argocd_redis`, because the default tag of
the chart trails the Redis patch versions. A `renovate.json` rule keeps that tag
on the Redis line of the chart.
At the start, Argo CD manages no applications. The Ansible and Terraform
resources that exist keep their current owners. Before you add one of these
resources to an Argo CD Application, explicitly move its ownership to Argo CD.
For a layer of the stack, add its name to the inventory list `gitops_owned`.
The stack playbook then skips that layer. See the
[inventory guide](../../inventory/README.md).

Argo CD renders plain YAML, kustomize and Helm charts from Git. The
`h3xinfra-apps` umbrella charts use `file://` dependencies only. The CI of that
repository rejects remote chart dependencies. `argocd-cm` turns on Helm
explicitly. It also turns off Jsonnet. Jsonnet is on by default.

## Prerequisites and configuration

This layer requires these items:

- K3s
- Cilium
- The `h3xinfra-platform-critical` PriorityClass
- The shared Envoy Gateway with its wildcard certificate and external DNS

Provision native Keycloak OIDC before you enable the layer. Dex is disabled.

Argo CD uses a public OIDC client with PKCE S256 for the browser sign-in and for
the CLI sign-in. An OIDC client secret is not necessary. Deploy this layer
directly after you provision Keycloak. The layer checks its configuration
before deployment.

To configure the layer, do these steps:

1. Copy `inventory/production/host_vars/k8s/argocd.yml` into the inventory of your environment.
2. Set the hostname, the HTTPS Gateway listener, the issuer, and the client ID.
3. Set the group-to-role policy.
4. Optional: list the client networks that can reach Argo CD in `argocd.server_allowed_cidrs`.
   Refer to [Networking and storage](#networking-and-storage).
5. Append this entry to your current `keycloak.clients` list. Keep the other clients.

```yaml
- name: argocd
  access_type: PUBLIC
  pkce_code_challenge_method: S256
  root_url: "https://argocd.app.{{ domain_name }}"
  redirect_uris:
    - "https://argocd.app.{{ domain_name }}/auth/callback"
    - "https://argocd.app.{{ domain_name }}/pkce/verify"
    - "http://localhost:8085/auth/callback"
  web_origins:
    - "https://argocd.app.{{ domain_name }}"
  groups_claim: true
```

The localhost callback supports `argocd login --sso` on the computer where the
owner runs the CLI. The `/pkce/verify` callback supports the browser sign-in.
Argo CD sets `enablePKCEAuthentication: true`. Keycloak enforces S256 code
challenges. The Keycloak clients that exist continue to use `CONFIDENTIAL` as
the default. They keep their secrets if you do not explicitly change them.

The Keycloak Terraform layer creates the public client and an
opt-in group membership mapper. The mapper puts short group names in ID/access tokens
and in userinfo. It does not require a realm-wide `groups` client scope. Do one of these two steps:

- Create the `argocd-admins` and `argocd-readonly` groups in Keycloak. Then
  assign the applicable users to them.
- Use groups that already exist in Keycloak in `argocd.rbac.policy_csv`.

The mapper uses `full_path = false`. Thus, subgroups that have the same name under different
parents give the same claim and match the same RBAC line. Use unique group
names across the realm for these bindings.

The built-in admin and anonymous access are disabled. Authenticated users have
no default access. Only explicitly mapped groups get privileges. The chart
still creates `argocd-secret` for the material that Argo CD uses for
signatures. But the release supplies no OIDC client secret. Restrict access to
namespace Secrets. Provider TLS verification stays enabled. Refer to the
upstream [Keycloak integration guide](https://argo-cd.readthedocs.io/en/stable/operator-manual/user-management/keycloak/).

To change a current confidential Argo CD client to a public client, do these
steps:

1. Remove its inventory secret.
2. Set the public/S256 options.
3. Add `/pkce/verify`.
4. Apply the Keycloak realm before you deploy Argo CD.
5. Start a new browser session for the new authentication flow.

## Deployment and verification

Run these commands from the public repository with your inventory path. If you
run them from the private parent repository, use `h3xinfra/playbooks/...`.

```bash
ansible-playbook -i /path/to/inventory playbooks/10-keycloak/standup.yml
ansible-playbook -i /path/to/inventory playbooks/10-keycloak/realm.yml
terraform -chdir=playbooks/10-keycloak/terraform apply
ansible-playbook -i /path/to/inventory playbooks/10-argocd/standup.yml
kubectl -n argocd get pods,httproutes,networkpolicies,securitypolicies
argocd login argocd.app.example.com --sso --grpc-web --skip-test-tls
```

`realm.yml` shows the Terraform plan of the realm and does not apply it. Read
the plan before you run `terraform apply`. See the
[Keycloak guide](../10-keycloak/README.md#realm).

The public stack and `h3xinfra-deploy-stack` do not deploy Argo CD or Keycloak.
Before, `argocd.enabled: true` added Argo CD to the public stack. The source no
longer contains that toggle. Use the direct layer commands above, or add this
play after `10-keycloak` in a downstream stack.

Do these checks:

1. Make sure that the HTTPRoute reports `Accepted` and `ResolvedRefs`.
2. Make sure that the certificate matches the hostname.
3. Make sure that SSO works.
4. Make sure that a member of `argocd-admins` can sync an Application.
5. Make sure that a member of `argocd-admins` cannot change an Application.
   For an Application with automated sync off, a sync to a different revision
   must fail with a permission error. Refer to [Permissions](#permissions).
6. Make sure that unmapped users cannot access applications.
7. If you set `argocd.server_allowed_cidrs`, make sure that the SecurityPolicy reports `Accepted`.
   A client in the list must get the UI. A client outside the list must get HTTP 403.

Use `--grpc-web` for the CLI over the same HTTPRoute. There is no separate gRPC endpoint. The initial
TLS-detection probe of the CLI uses native gRPC, also when you use `--grpc-web`. Thus, the probe can time out
behind this HTTPRoute. The `--skip-test-tls` flag skips that probe. HTTPS certificate
verification stays enabled.

Do not use `--insecure` or `--plaintext` as a replacement.

## Permissions

The application controller has the default ClusterRole of the chart: all
verbs on all resources of the cluster
(`controller.clusterRoleRules.enabled: false`). Argo CD deploys platform
components from Git. These components contain cluster-scoped objects, for
example CRDs, ClusterRoles and namespaces. A list of namespaces cannot give
access to these objects.

WARNING: With this role, a change of the Git source of an Application can
change each object of the cluster. Protect each source repository and its
branch rules. Use AppProjects to limit the repositories, the destination
namespaces and the kinds of each Application.

WARNING: With this role, a user with `role:admin` in the UI has the
permissions of `cluster-admin`. This user can change the source of an
Application, and the controller applies the result. Give `role:admin` to a
group only if each member can have these permissions.

The example policy in `argocd.rbac.policy_csv` gives `role:admin` to no
group:

- `argocd-admins` can read each Application, sync it and read the pod logs.
- `argocd-readonly` can read.

No group of the example has the RBAC actions `create`, `update`, `delete`,
`override` or `rollback`. To change an Application, change its source in
Git, or use the admin kubeconfig.

`argocd-cm` has two settings that limit the RBAC action `sync`:

- `application.sync.requireOverridePrivilegeForRevisionSync: "true"`: a sync
  to a revision that the Application does not name needs the action
  `override`.
- `server.rbac.rollback.enforce.enable: "true"`: a rollback needs the action
  `rollback`.

Without these settings, `sync` allows a sync to each revision of the
repository and a rollback, when the automated sync of the Application is
off. Such a sync does not obey the branch rules of the repository. With the
settings, a user with `sync` deploys only the revision that the Application
names. That user can select the options of one sync, for example `Prune`,
`Replace` and `Force`. `role:admin` has `override` and `rollback`. A sync
with `argocd app sync --core` does not use the Argo CD API server, thus
these rules do not apply to it.

The API server keeps a limited role:

- The chart default gives the API server `get`, `patch` and `delete` on all
  resources, and this includes all Secrets. This layer does not use that
  default.
- Cluster-wide, the API server can only read and update Applications and
  ApplicationSets (`server.clusterRoleRules`).
- The UI uses the ServiceAccount `argocd-server`. For each destination
  namespace where you use the UI, bind a Role to this ServiceAccount. Give
  `get` on the kinds that the AppProjects allow and on `pods/log`, and
  `create` and `list` on events. Give `delete` and `patch` only for the UI
  actions that you use.

`argocd-cm` keeps `resource.respectRBAC: normal`. The controller does not
watch a kind that it cannot list. With the cluster-wide role, this setting
has an effect only if the API server refuses a list.

The Roles of the chart in the Argo CD namespace do not change. They give
access to the Argo CD objects and to the Secrets and ConfigMaps of that
namespace.

### Cluster Secret

A cluster Secret for `https://kubernetes.default.svc` is optional. Without
it, the controller watches all namespaces and the cluster-scoped kinds. These
facts come from the upstream
[cluster documentation](https://github.com/argoproj/argo-cd/blob/v3.6.6/docs/operator-manual/declarative-setup.md#clusters):

- A `namespaces` list limits the controller to these namespaces. Then the
  controller also ignores the cluster-scoped kinds, unless `clusterResources`
  is `"true"`.
- Argo CD reads `clusterResources` only when the Secret has a `namespaces`
  list.

An older version of this layer gave the controller no cluster-wide
permission. An installation from that version has a cluster Secret with a
`namespaces` list and `clusterResources: "false"`. With the cluster-wide
role, the Secret has no `namespaces` key:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: argocd-cluster-in-cluster
  namespace: argocd
  labels:
    argocd.argoproj.io/secret-type: cluster
stringData:
  name: in-cluster
  server: https://kubernetes.default.svc
  clusterResources: "true"
  config: '{"tlsClientConfig":{"insecure":false}}'
```

The Secret has no credential. For this server address without a token,
Argo CD uses the token of its own ServiceAccount.

To change an installation that has a `namespaces` list, do these steps in
this sequence:

1. Deploy this layer. The controller gets the cluster-wide ClusterRole.
2. Remove the `namespaces` key from the cluster Secret.
3. Set `clusterResources` to `"true"` in the cluster Secret.

WARNING: Do not change the cluster Secret before step 1. Without the
ClusterRole, the controller lists each kind in all namespaces, and each list
fails. The controller then removes each kind from its cache.

To go back, do these steps in this sequence:

1. Put the `namespaces` list and `clusterResources: "false"` back in the
   cluster Secret.
2. Deploy the layer with the old values.

To make sure that the permissions are correct, do these checks after a change:

1. Make sure that each Application is `Synced` and `Healthy`.
2. Make sure that the controller log has no `forbidden` error.
3. Make sure that the resource tree in the UI shows the pods, and that the
   pod logs open.

## Networking and storage

The HTTPRoute attaches only to the selected HTTPS listener. The shared Gateway
does the HTTP redirects and the TLS. The backend uses HTTP on port 8080. A NetworkPolicy
allows access to the backend only from Envoy pods in the configured Gateway namespace. The server
Service is ClusterIP. Native Argo CD authentication applies to UI and API calls.
There is no Gateway OIDC policy. The HTTPRoute does not expose metrics.

`argocd.server_allowed_cidrs` is an optional source gate. If the list is not empty,
the playbook deploys a SecurityPolicy for the HTTPRoute. Envoy then answers HTTP 403
to every client outside the list, before the request gets to Argo CD. This also
applies to the CLI. If the list is empty (the default), the playbook deletes the
policy. Then the Argo CD sign-in is the only gate. Argo CD polls Git. Thus, the
Internet does not need the route. If you add Git webhooks, the webhook sender
must be in the list.
The gate uses the client address that Envoy receives. Thus, make sure that the
router does not change the source address of clients.

The chart has an allow-all NetworkPolicy for the server. This policy is disabled. The release supplies
a replacement policy that allows only the Gateway. Other components use upstream ingress
policies and a namespace-wide default-deny ingress policy. Egress stays unrestricted
for DNS, Keycloak HTTPS, Git/Helm sources and Kubernetes APIs. Service IPs prefer dual stack.

This installation has a single replica with limits for CPU, memory and temporary
storage. The limits include init containers and the Redis credential hook.

The application controller has a memory limit of 2 GiB. It lists all watched
kinds at start and every 10 minutes. Each sync operation also
loads the OpenAPI schema of the cluster. A sync of many Applications at the
same time can thus use more than 1 GiB for some seconds. `GOMEMLIMIT` is
`1800MiB`. Thus, the Go runtime starts garbage collection before the
container gets to its memory limit.

The Redis and repository caches are disposable. Thus, no PVC or Longhorn volume is
necessary. The durable state is in Kubernetes. It includes the Application,
ApplicationSet and AppProject objects, the repository/cluster Secrets, and the
configuration.

Before removal, make a secure backup of this durable state. Also protect the backups of the cluster datastore.
Keep the desired application definitions in Git. Provision repository credentials separately.

## Metrics

The application controller, the server, the repo-server and the
ApplicationSet controller each have a metrics Service and a ServiceMonitor.
The chart renders the ServiceMonitors only when the cluster serves the API
`monitoring.coreos.com/v1` (kube-prometheus-stack). The metrics port of each
component admits only the namespace `monitoring`:

- The chart policies of the controller, the repo-server and the
  ApplicationSet controller use `global.networkPolicy.metricsNamespaceSelector`.
  With metrics on, the chart also renders the policy of the ApplicationSet
  controller.
- The release supplies the policy `<prefix>-main-server-metrics` for the
  server.

Bootstrap note: the ServiceMonitor CRD comes from the `22-monitoring` layer,
and the standup applies that layer after this layer. On a standup from bare
nodes, this layer thus makes no ServiceMonitor. Run this layer again after
`22-monitoring`.

The controller exports `argocd_app_info` for each Application. The parameter
`controller.metrics.application.conditions` (`argocd-cmd-params-cm`) lists
`SyncError`, `InvalidSpecError` and `ComparisonError`. The controller exports
`argocd_app_condition` only for these condition types. The alerts of the
monitoring stack use both metrics. A change of the parameter restarts the
Argo CD pods.

## Removal and recovery

`teardown.yml` uninstalls the Helm release with its Argo CD Secret and its
HTTPRoute. It keeps the namespace, CRDs and GitOps custom resources. It also
keeps the optional server SecurityPolicy. Thus, a later standup does not start
without the gate. The managed workloads continue to run without
reconciliation. The automatic stack teardown does not include this layer. This
is intentional.

You can delete the namespace, the CRDs or the Applications of this layer separately.
If you do, Application finalizers can cascade these deletions to the managed workloads.
This playbook does not do these deletions.

To recover the layer, do these steps:

1. Restore the retained application definitions and the separately managed Secrets, as necessary.
2. Review the source revisions and policies of the retained Applications.
3. Run standup again with the same release name, namespace and public OIDC client.

The retained Applications start reconciliation again. This includes any configured
automated sync/prune. Thus, do step 2 before you restart.

## Validation

```bash
python3 -m unittest discover -s playbooks/10-argocd/tests -v
```

The tests download the pinned upstream chart into a temporary directory. They render
the actual playbook values with example hosts and a public client. For offline runs, set `ARGOCD_CHART_DIR` to a
chart that you downloaded before. The render checks cover these items:

- HTTPS routing
- PKCE configuration
- RBAC
- Ingress isolation
- The optional source gate
- Resources
- CRD retention

More tests check the friendly failure messages of the Ansible configuration
checks. These tests require Helm and Ansible. Mocked Terraform client and group
contracts run together under [`10-keycloak/tests`](../10-keycloak/tests). They
cover public PKCE clients and the confidential clients that exist. They do not
load deployment state or generated tfvars. Cluster admission and actual
browser/CLI sign-ins still require deployment checks.
