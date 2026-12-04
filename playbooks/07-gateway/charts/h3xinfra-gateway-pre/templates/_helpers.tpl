{{/* Preserve release-based names unless fullnameOverride is set. */}}
{{- define "h3xinfra-gateway-pre.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/* Common resource labels; these charts do not create workload selectors. */}}
{{- define "h3xinfra-gateway-pre.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
app.kubernetes.io/name: {{ default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Name of the wildcard certificate Secret produced by cert-manager.
*/}}
{{- define "h3xinfra-gateway-pre.wildcardSecretName" -}}
{{- printf "%s-wildcard-certificate" (include "h3xinfra-gateway-pre.fullname" .) }}
{{- end }}

{{/*
Name of the shared Gateway resource.
*/}}
{{- define "h3xinfra-gateway-pre.gatewayName" -}}
{{- printf "%s-shared" (include "h3xinfra-gateway-pre.fullname" .) }}
{{- end }}

{{/*
Egress rule: DNS to the cluster DNS pods.
*/}}
{{- define "h3xinfra-gateway-pre.egressDNS" -}}
- toEndpoints:
    - matchLabels:
        k8s:io.kubernetes.pod.namespace: kube-system
        k8s-app: kube-dns
  toPorts:
    - ports:
        - {port: "53", protocol: UDP}
        - {port: "53", protocol: TCP}
{{- end }}

{{/*
Egress rules: the OIDC issuer host. It resolves to the Gateway addresses. On
the IPv6 VIP, Cilium sends the connection to an Envoy pod, on the container
port of the HTTPS listener (Envoy Gateway adds 10000 to port 443). The
cidrs are the other addresses of the host, for example a public IPv4
address that the router sends back to the VIP. Argument: a dict with
namespace, gatewayName and cidrs.
*/}}
{{- define "h3xinfra-gateway-pre.egressIssuer" -}}
- toEndpoints:
    - matchLabels:
        k8s:io.kubernetes.pod.namespace: {{ .namespace | quote }}
        app.kubernetes.io/component: proxy
        gateway.envoyproxy.io/owning-gateway-name: {{ .gatewayName | quote }}
        gateway.envoyproxy.io/owning-gateway-namespace: {{ .namespace | quote }}
  toPorts:
    - ports:
        - {port: "10443", protocol: TCP}
{{- with .cidrs }}
- toCIDR:
    {{- toYaml . | nindent 4 }}
  toPorts:
    - ports:
        - {port: "443", protocol: TCP}
{{- end }}
{{- end }}
