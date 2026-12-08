# 10-intel-gpu: Intel GPU device plugin

This layer installs the Intel GPU device plugin
([intel/intel-device-plugins-for-kubernetes](https://github.com/intel/intel-device-plugins-for-kubernetes),
`deployments/gpu_plugin`). The plugin finds the Intel GPUs of each node and
registers them with the kubelet as the resource `gpu.intel.com/i915`.

A pod gets one GPU when its container has this limit:

```yaml
resources:
  limits:
    gpu.intel.com/i915: 1
```

The plugin then gives the container the device files of that GPU
(`/dev/dri/cardN` and `/dev/dri/renderDN`). Plex uses them to transcode video
with the GPU.

## What the layer deploys

| Object | Purpose |
| --- | --- |
| Namespace `intel-gpu` | Pod Security `privileged`, because the plugin needs hostPath volumes. Audit and warn stay `restricted`. |
| DaemonSet `h3xinfra-intel-gpu-main` | The upstream DaemonSet. It runs on the amd64 nodes, with the priority class `h3xinfra-platform-critical`. |
| CiliumNetworkPolicy `h3xinfra-intel-gpu-main-deny-all` | Denies all ingress and egress. The plugin talks to the kubelet through a socket file only. |

The plugin container:

- has no service account token;
- keeps no Linux capability and cannot get more privileges;
- has a read-only root file system;
- reads `/dev` of the node read-only;
- writes its socket to `/var/lib/kubelet/device-plugins` and CDI files to
  `/var/run/cdi`.

## Settings

- `image_versions.intel_gpu_plugin` (group_vars `all/versions.yml`): the image
  tag with its digest, `<version>@sha256:<digest>`. The playbook stops if the
  digest is not there. Renovate updates the value.
- `intel_gpu.namespace` and `intel_gpu.release_name_prefix` (host_vars
  `k8s/intel_gpu.yml`).
- `intel_gpu.shared_dev_num` (default 1): the number of containers that can
  use one GPU at the same time. With 1, a second pod that requests a GPU stays
  Pending on a node where the GPU is in use.

## Deploy

```sh
ansible-playbook -i inventory/production playbooks/10-intel-gpu/standup.yml
```

The last task shows the number of GPUs of each node. A node with an Intel iGPU
shows 1. A node with no Intel GPU shows `none`.

## Check

```sh
kubectl get nodes -o custom-columns=NAME:.metadata.name,GPU:.status.allocatable.gpu\\.intel\\.com/i915
kubectl -n intel-gpu logs daemonset/h3xinfra-intel-gpu-main
```

On the node, the driver must be `i915` and the GuC and HuC firmware must load:

```sh
lspci -nnk -s 00:02.0
sudo dmesg | grep -E 'GuC|HuC'
```

## Remove

```sh
ansible-playbook -i inventory/production playbooks/10-intel-gpu/teardown.yml -e confirm_destroy=yes-destroy-data
```

CAUTION: After the removal, a pod that requests `gpu.intel.com/i915` stays
Pending. Remove the limit from that pod first.
