# Envoy Gateway

This document describes the restricted Pod Security and the
[egress policy](#egress-policy) of the Gateway namespace.

## Restricted Pod Security

`standup.yml` defaults the Gateway namespace to `enforce: restricted`. It
also sets `audit` and `warn` to `restricted`. A merge of this source does not
run the playbook. It does not change the live namespace labels. There were no
live admission checks and no rollout for this change. Follow the attended
sequence below. Complete steps 1–3 before you change the label. Complete step 5
before the replacements or the reconciliation of the updated layer.

### Offline evidence and its limits

The reviewed Envoy Gateway pin is `1.10.0`, upstream commit
`02e9f89d1c1dc16b723de48fa3289dfa413a6e01`. Its
[generated default proxy Deployment](https://github.com/envoyproxy/gateway/blob/02e9f89d1c1dc16b723de48fa3289dfa413a6e01/internal/infrastructure/kubernetes/proxy/testdata/deployments/default.yaml)
contains `envoy` and `shutdown-manager`. Both run as non-root with UID/GID
65532. Both have privilege escalation disabled, all capabilities dropped and
RuntimeDefault seccomp. There are no default init containers. The
[generator applies these security defaults independently of resource overrides](https://github.com/envoyproxy/gateway/blob/02e9f89d1c1dc16b723de48fa3289dfa413a6e01/internal/infrastructure/kubernetes/proxy/resource.go#L512-L553).
The Deployment overrides of the local EnvoyProxy change only replicas,
resources and affinity. They include a resources-only StrategicMerge patch for
shutdown-manager.

This evidence describes the pinned generator and the reviewed overrides. It
does not prove the installed version, the live Pods, admission mutations or
future overrides. The controller Helm render does not include the generated
proxies. Review the controller, the certgen hook Job and the generated proxy
workloads separately. Include every normal, init and ephemeral container. A
test that checks only EnvoyProxy objects does not check actual Pod templates.

### Attended deployment gate

1. Verify the target kubeconfig/context, the actual namespace and the current
   PSA labels/version. The effective `gateway.pod_security_enforce` must be
   `restricted`. Before deployment, fix any older inventory override. Record
   the installed and desired Gateway chart/images and Kubernetes version. Do
   not infer them from the source pin. To make sure that a passed check cannot
   bypass the policy, check the namespace, caller and RuntimeClass PSA
   exemptions. Coordinate a window without other rollouts, drains or updates.
   Record the actual controller/proxy readiness and endpoint availability.
   Record which HTTP, HTTPS/TLS and authentication canaries work. Include each
   configured address family.
2. The owner first runs the namespace-label dry run:

   ```sh
   kubectl label --dry-run=server --overwrite ns envoy-gateway-system pod-security.kubernetes.io/enforce=restricted
   ```

   If the inventory uses another namespace name, use the verified namespace.
   Review all warnings and errors. Exit status zero alone is not sufficient.
   If there is a violation, stop. Fix the responsible configuration before you
   try again. This
   [check covers only the current Pods](https://kubernetes.io/docs/tasks/configure-pod-container/enforce-standards-namespace-labels/#add-labels-to-existing-namespaces-with-kubectl).
   It does not cover a completed/absent certgen hook or a future generated Pod.
3. Review the intended controller and certgen hook Pod templates from the
   exact Helm chart/values. Also review the actual generated proxy templates
   against the desired EnvoyProxy configuration. Include shutdown-manager and
   any additional init/ephemeral containers, injected sidecars, volumes and
   host access. Before you continue, fix the differences from the pinned
   evidence.
4. After those checks, the owner applies only the reviewed change to the
   namespace label. Then the owner verifies that `enforce=restricted` is
   active, with restricted audit and warning levels. Do not stop the current
   healthy Pods while you check their replacements. Do not use the full
   standup playbook as a shortcut for this first label change. That playbook
   also reconciles CRDs and Helm releases.
5. Do a server-side dry run of **Pod creation** under the active restricted
   policy. Do it for each intended controller, certgen hook and generated
   proxy template:

   ```sh
   umask 077
   kubectl create --dry-run=server -n envoy-gateway-system -f reviewed-pods.yaml -o yaml > reviewed-pods.admitted.yaml
   ```

   Prepare that file from the complete intended Pod templates. Keep their
   labels, annotations, ServiceAccounts and Pod specs. Use unique review
   names. Omit server-generated identity/status fields. Keep both files in an
   owner-only directory outside Git and shared logs. Check the returned Pod
   specs for admission mutations. Review all warnings/errors. Do not publish
   sensitive contents. A proposed addition of an ephemeral container needs a
   separate review through its `pods/ephemeralcontainers` API path. The
   admission check for Pod creation does not cover that later operation. A
   successful Deployment or Job dry run alone is not proof of enforcement.
   [PSA enforce applies to the Pods that result](https://kubernetes.io/docs/concepts/security/pod-security-admission/#workload-resources-and-pod-templates).
6. Only after these gates, do the reviewed reconciliation and the controlled
   replacements one at a time. Before each replacement, verify the available
   capacity and the healthy endpoints that serve traffic. Wait until the
   replacement becomes Ready. Then check the Gateway/route status,
   admission/events, TLS, routing and authentication canaries again before you
   continue. Check each configured address family. Keep capacity to serve
   traffic at all times. Do not delete all proxies. Do not assume replica
   counts. Do not combine this work with a node drain. Each time the approved
   reconciliation runs the certgen hook, check that the hook completes.
7. Record the actual versions and labels. Also record the warning-free
   admission results, the workload identities and the availability/canary
   results. The source merge, the label enforcement and a successful attended
   rollout are separate milestones.

A dry-run admission does not prove scheduling, image startup or certificate
generation. It also does not prove that the proxies handle traffic. Stop
further replacements if one of these occurs: an admission denial, a failed
hook, lost readiness/endpoints or a failed canary. Keep the healthy instances
in service. Fix the responsible configuration. Do not lower PSA, add
exemptions, remove security fields or bypass checks to make the rollout pass.
Any recovery operation needs its own reviewed scope.

The namespace policy follows `latest` if it has no explicit version. Do this
review again for each Kubernetes/Envoy Gateway version update and each change
to the generated workload overrides. An earlier success is not evidence for a
new version. See
[the cluster PSA guidance](../01-k3s/README.md#pod-security-admission).

## Egress policy

The chart `h3xinfra-gateway-pre` can add CiliumNetworkPolicies that block
all egress of the Gateway pods, with the exceptions in the table. Each
policy selects its pods for egress only. The ingress of the pods does not
change.

| Policy | Pods | Allowed egress |
| --- | --- | --- |
| `<prefix>-pre-controller-egress` | Envoy Gateway controller | DNS, the Kubernetes API (TCP 6443) and the OIDC issuer |
| `<prefix>-pre-certgen-egress` | certgen Job (Helm hook) | DNS and the Kubernetes API |
| `<prefix>-pre-proxy-egress` | Envoy proxies | DNS, the controller xDS port (TCP 18000), the OIDC issuer and the route backends |

`<prefix>` is `gateway.release_name_prefix`.

The controller gets the OIDC discovery document of each SecurityPolicy. The
proxies get the tokens and the JWKS. If the issuer host has a route on this
Gateway, its name resolves to the Gateway addresses:

- For the IPv6 VIP, Cilium sends the connection directly to an Envoy pod on
  TCP 10443. The policies allow this path.
- For a public IPv4 address that the router sends back to the VIP, the
  connection leaves the cluster. Put that address in `issuer_cidrs`.

### Inventory keys

| Key | Default | Description |
| --- | --- | --- |
| `gateway.egress_policy.controller` | `false` | Adds the controller policy and the certgen policy. |
| `gateway.egress_policy.proxy` | `false` | Adds the proxy policy. It needs `backends`. |
| `gateway.egress_policy.backends` | `[]` | Route backends in the cluster. Each entry has `namespace` and `ports`. Use the container port (the `targetPort` of the Service), not the Service port. |
| `gateway.egress_policy.external_backends` | `[]` | Route backends outside the cluster. Each entry has `cidrs` and `ports`. Use the addresses of the FQDN of each `Backend`. |
| `gateway.egress_policy.issuer_cidrs` | `[]` | Addresses of the OIDC issuer host other than the Gateway VIP (TCP 443). |

CAUTION: The proxies cannot reach a backend that is not in the inventory.
Envoy then sends HTTP 503 for the route. Before you add an HTTPRoute or a
`Backend`, add its backend to the inventory. Then run this playbook. When the
address of an external backend or of the issuer host changes, change the
inventory first.

To find the backends, use these commands. For each Service, find its
`targetPort`:

```sh
kubectl get httproute -A -o custom-columns='NS:.metadata.namespace,NAME:.spec.rules[*].backendRefs[*].name,PORT:.spec.rules[*].backendRefs[*].port'
kubectl get backend.gateway.envoyproxy.io -A -o custom-columns='NS:.metadata.namespace,ENDPOINTS:.spec.endpoints'
```

### Rollout

Each Cilium agent shows the flows of its own node only. Do the Hubble checks
on each node that runs a Gateway pod.

1. Record the current egress flows for some minutes:
   `hubble observe --from-namespace <namespace> --traffic-direction egress`.
   Compare the destinations with the inventory lists.
2. Render the chart with the inventory values. Do a server-side dry run of
   the policies with `kubectl apply --dry-run=server -f <file>`.
3. Make sure that all SecurityPolicies have `Accepted=True`:
   `kubectl get securitypolicy -A`.
4. Set `controller: true`. Run this playbook. Wait 10 minutes. Make sure that
   the SecurityPolicies stay `Accepted=True` and that the controller log has
   no new errors. Look for `DROPPED` flows from the controller.
5. Optional: put the proxy endpoints in the Cilium policy audit mode. On the
   agent of each proxy node, run
   `cilium-dbg endpoint config <endpoint-id> PolicyAuditMode=Enabled`.
   Cilium then records the drops of the new policy as `AUDIT`, but does not
   drop the packets.
6. Set `proxy: true`. Run this playbook. Open each route and sign in through
   OIDC. Look for `DROPPED` flows (or `AUDIT` flows in audit mode) from the
   proxies for 15 minutes: `hubble observe --from-namespace <namespace>
   --verdict DROPPED`.
7. If you used the audit mode, fix the inventory for each `AUDIT` flow. Then
   set `PolicyAuditMode=Disabled` on each endpoint. A new pod starts without
   the audit mode.

### Rollback

Set the key to `false`. Then run this playbook. Helm removes the policy. For
a fast rollback, delete the policy:
`kubectl -n <namespace> delete ciliumnetworkpolicy <name>`. The next playbook
run adds the policy again if the key is still `true`.
