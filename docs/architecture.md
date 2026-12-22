# Cluster Architecture

This document describes the architecture of the H3x Kubernetes cluster infrastructure.

## Overview

The public repository supplies node configuration and K3s.
The topology below describes an example with a separate GitOps
deployment. The operator supplies the network, storage, platform
and workloads. Match their revisions to the cluster configuration.

## Deployment Flow

1. [Prepare the nodes and install K3s](../playbooks/stack-standup.yml).
   The stack connects to the API and shows the cluster status.
   Nodes can show `NotReady` before you install a CNI.
2. Install the CNI. Check node readiness. Then run the separate
   [CoreDNS play](../playbooks/01-k3s/coredns.yml).
3. Install the platform from your deployment source.
   Prepare storage and recover data before you start applications.
4. Verify Keycloak and its database before you use the separate
   [realm plan](../playbooks/10-keycloak/README.md). Verify the
   clients before you enable the applications that use them.

## Node Topology

The cluster uses a **dedicated control-plane** model. There are two node roles:

| Role | Nodes (example) | Schedulable for | Taint |
|---|---|---|---|
| **Server** (control-plane + etcd) | 3 nodes (quorum) | Kubernetes control-plane components, Cilium, kured, and other system DaemonSets that explicitly tolerate the taint | `CriticalAddonsOnly=true:NoSchedule` |
| **Agent** (workload) | 5+ nodes | All workloads: Longhorn storage, platform applications (Mailu, Keycloak) and other applications (for example Plex and the *arr stack) | none |

### Why dedicated control-plane

Stateful workloads stay off the control-plane nodes. These workloads include Longhorn replicas, PostgreSQL data, *arr SQLite databases, and the Plex library. This gives these results:

- An application with a fault cannot cause an OOM kill of kube-apiserver / etcd / kubelet on a node of the quorum.
- A reboot of a control-plane node has an effect only on control-plane availability. It has no effect on storage availability.
- The 3-node etcd quorum stays small and predictable. A larger quorum increases the write latency.

### How the taint is honored

Control-plane nodes have the `CriticalAddonsOnly=true:NoSchedule` taint. Thus, **only pods that explicitly tolerate the taint can go on these nodes**. There are two results:

- **System DaemonSets that must run on every node** tolerate **all** taints with `tolerations: [{operator: Exists}]`. Examples are the Cilium CNI agent, the kured reboot daemon, the csi-driver-smb node plugin, and longhorn-manager. These DaemonSets run on the full 8-node fleet. Thus, the functionality is the same on all nodes.
- **Workloads** have no special tolerations. Examples are Longhorn replicas, CloudNativePG (CNPG) PostgreSQL, Keycloak, the *arr applications, Plex, and qbittorrent. These workloads go only on the 5 agent nodes. Longhorn shows 5 storage providers, not 8. This is the intended design.

### Implications

- **Longhorn replica count vs node count**: 5 agent nodes can hold storage, and the replica count is `defaultReplicaCount: 3`. Thus, 2 agent nodes can fail at the same time without data loss.
- **Workload HA spread**: Anti-affinity policies operate in the 5-agent pool.
- **Control-plane node reboots**: A reboot has an effect only on the control-plane. The 3-node etcd quorum tolerates 1 node that is down.

## Network Architecture

### Pod Networking
- **IPv4 Pod CIDR**: 10.42.0.0/16 (with /24 per node)
- **IPv6 Pod CIDR**: 2001:db8:cafe:0::/96 (with /112 per node)

### Service Networking
- **IPv4 Service CIDR**: 10.43.0.0/16
- **IPv6 Service CIDR**: fd00:cafe:43::/112

### Load Balancer Pools

MetalLB announces dedicated pools for each Service through L2 ARP/NDP. Each
pool disables automatic assignment. Each LoadBalancer Service names its pool.
The core layer creates no general-purpose pool.

### Manual Service IP Allocations
- **Envoy Gateway (shared) IPv4**: 192.168.101.100/32
- **Envoy Gateway (shared) IPv6**: 2001:db8:face::100/128
- **Mailu IPv4**: 192.168.101.101/32
- **Mailu IPv6**: 2001:db8:face::101/128

### Public IP Addresses
- **Mailu Public IPv4**: 203.0.113.10 (example)
- **Mailu Public IPv6**: 2001:db8:face::101

## Deployed Services

### Core Platform Services

Use the platform repository for charts, image pins, deployment rules
and client access. Verify the live image digests after each update.

### Application Services
- **Mailu**: Self-hosted email server with web interface
  - Domain: example.com
  - Hostnames: mail.app.example.com, mail.example.com
  - External SMTP relay through smtp2go.com
- **Keycloak**: Identity and access management
  - Hostname: identity.app.example.com
  - Deployed with the Keycloak Operator (`k8s.keycloak.org/v2beta1` CR)
  - PostgreSQL backend that CNPG manages (`postgresql.cnpg.io/v1` Cluster)

### DNS Management
- **Managed Domains**: example.com, *.example.com, example.org, *.example.org, example.net
- **Cloudflare Integration**: Automatic DNS-01 ACME challenges
- **Wildcard Certificates**: Automatic for *.app.example.com and other domains

## Deployment Patterns

### Network Interface Configuration
The cluster uses the primary network interface: `eth0` (or your primary interface).
This setting is important for the Cilium IPv6 multicast device configuration.

## Security Considerations

- Cilium implements the network policies.
- A dedicated configuration controls anonymous access to health endpoints.
- cert-manager automatically manages the TLS certificates with Let's Encrypt.
- ExternalDNS automatically manages the DNS records with Cloudflare.
- Keep credentials in protected storage. Use Ansible Vault for inventory secrets.
- The Mailu email server includes an SMTP relay configuration for external delivery.
- Keycloak gives centralized identity and access management.
- Longhorn storage includes an encrypted backup to a CIFS share.


## Maintenance Procedures

See [operations.md](operations.md) for detailed maintenance procedures.
