{{/*
Strata chart helpers.
*/}}

{{- define "strata.secretName" -}}
{{- if .Values.secrets.existingSecret -}}
{{- .Values.secrets.existingSecret -}}
{{- else -}}
strata-secrets
{{- end -}}
{{- end -}}

{{/*
S3 endpoint used by the MonoFS fetchers. Defaults to the bundled path-style
s3-emulator Service; set monofs.objectStorage.endpoint to use an external
S3-compatible store (MinIO, Ceph RGW, cloud S3, ...).
*/}}
{{- define "strata.s3Endpoint" -}}
{{- if .Values.monofs.objectStorage.endpoint -}}
{{- .Values.monofs.objectStorage.endpoint -}}
{{- else -}}
{{- printf "http://monofs-s3.%s.svc.cluster.local:9000" .Release.Namespace -}}
{{- end -}}
{{- end -}}

{{/*
secretValue renders a base64 value, preferring an explicit value, then the
value already present in the cluster (so upgrades do not rotate secrets), then
a generated value.
Usage: include "strata.secretValue" (list $root $existing $key $provided)
*/}}
{{- define "strata.secretValue" -}}
{{- $existing := index . 1 -}}
{{- $key := index . 2 -}}
{{- $provided := index . 3 -}}
{{- $encoding := "alpha" -}}
{{- if ge (len .) 5 -}}{{- $encoding = index . 4 -}}{{- end -}}
{{- $value := "" -}}
{{- if $provided -}}
{{- $value = $provided -}}
{{- else if and $existing (index $existing.data $key) -}}
{{- $value = index $existing.data $key | b64dec -}}
{{- else if eq $encoding "numeric" -}}
{{- $value = randNumeric 64 -}}
{{- else -}}
{{- $value = randAlphaNum 64 -}}
{{- end -}}
{{- $value | b64enc -}}
{{- end -}}

{{/*
partitionBundle renders a ConfigMap that contains one Guardian partition bundle:
config.yaml, intent.yaml, and payload.yaml. The payload is the chart-rendered
Kubernetes manifest from files/partitions/<name>.yaml, so Helm stays the values
renderer while Guardian owns the applied resources.

Usage:
  include "strata.partitionBundle" (dict
    "name" "doctor"
    "role" "observability"
    "root" $
    "namespace" .Release.Namespace
    "payloadNamespace" .Release.Namespace   # "" for payloads with cluster-scoped objects
    "probes" (list (dict "name" "doctor-query" "type" "http" "url" "..."))
  )
*/}}
{{- define "strata.partitionBundle" -}}
{{- $root := .root -}}
{{- $name := .name -}}
{{- $role := .role -}}
{{- $namespace := .namespace -}}
{{- $payloadNamespace := .payloadNamespace -}}
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: strata-partition-{{ $name }}
  namespace: {{ $namespace }}
  labels:
    app.kubernetes.io/name: strata
    app.kubernetes.io/instance: {{ $root.Release.Name }}
    strata.io/partition-bundle: "true"
data:
  config.yaml: |
    apiVersion: guardian/v1alpha1
    kind: Partition
    metadata:
      name: {{ $name }}
      labels:
        role: {{ $role }}
    spec:
      defaults:
        probes:
          enabled: true
          allowExternal: true
      deletionPolicy: destroy
      reconciliation:
        mode: auto
        interval: 1m
      labels:
        stack: k8s
        component: {{ $name }}
        topology: kubernetes
        managedBy: guardian
  intent.yaml: |
    apiVersion: guardian/v1alpha1
    kind: Intent
    metadata:
      name: platform
    spec:
      intentType: standard
      targetPusher: k8s-main
      target:
        cluster: k8s-main
        namespace: {{ $namespace }}
      locked: false
      assets:
        - type: K8sResource
          name: payload
          payload:
            k8s: /partitions/{{ $name }}/payloads/platform.yaml
          properties:
            namespace: {{ $payloadNamespace | quote }}
    {{- range $probe := .probes }}
        - type: Probe
          name: {{ $probe.name }}-health
          dependsOn:
            - payload
          properties:
            type: {{ $probe.type }}
    {{- if eq $probe.type "http" }}
            url: {{ $probe.url }}
    {{- else }}
            address: {{ $probe.address }}
            port: {{ $probe.port }}
    {{- end }}
            interval: 30s
            timeout: 3s
            retries: 2
    {{- end }}
  payload.yaml: |
{{ tpl ($root.Files.Get (printf "files/partitions/%s.yaml" $name)) $root | indent 4 }}
{{- end -}}
