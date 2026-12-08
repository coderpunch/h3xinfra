{{- define "h3xinfra-intel-gpu-main.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "h3xinfra-intel-gpu-main.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}

{{- define "h3xinfra-intel-gpu-main.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{ include "h3xinfra-intel-gpu-main.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "h3xinfra-intel-gpu-main.selectorLabels" -}}
app.kubernetes.io/name: {{ include "h3xinfra-intel-gpu-main.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}
