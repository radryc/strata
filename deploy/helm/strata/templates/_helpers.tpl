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

{{- define "strata.pqSecretName" -}}
{{- if and .Values.pq .Values.pq.existingSecret -}}
{{- .Values.pq.existingSecret -}}
{{- else -}}
strata-pq
{{- end -}}
{{- end -}}

{{/*
Whether Guardian should allow privileged workloads. Operators can opt in via
guardian.allowUnsafeWorkloads. The built-in Agent terminal fuse-sidecar mode
also requires a privileged FUSE mounter, so treat that mount mode as an
implicit opt-in. Keep the same answer for guardiand, every Kubernetes pusher
and the strata-bootstrap partition push Job, otherwise the Agent partition is
rejected by workload hardening during push or reconcile.
*/}}
{{- define "strata.allowUnsafeWorkloads" -}}
{{- $guardian := default dict .Values.guardian -}}
{{- $agent := default dict .Values.agent -}}
{{- $terminal := default dict $agent.terminal -}}
{{- $mountMode := $terminal.mountMode | default "fuse-sidecar" -}}
{{- $fuseSidecar := and ($agent.enabled | default false) ($terminal.enabled | default false) (eq $mountMode "fuse-sidecar") -}}
{{- if or ($guardian.allowUnsafeWorkloads | default false) $fuseSidecar -}}
true
{{- else -}}
false
{{- end -}}
{{- end -}}

{{/*
OpenTelemetry collector addresses. The collector runs in its own `otel`
namespace so the canonical in-cluster endpoint
otel-collector.otel.svc.cluster.local:4317 resolves for Atlas, Guardian-managed
Compute assets, and chart workloads.
*/}}
{{- define "strata.otelCollectorName" -}}
{{- .Values.otelCollector.name | default "otel-collector" -}}
{{- end -}}

{{- define "strata.otelCollectorNamespace" -}}
{{- .Values.otelCollector.namespace | default "otel" -}}
{{- end -}}

{{- define "strata.otelGrpcHostPort" -}}
{{- printf "%s.%s.svc.cluster.local:%v" (include "strata.otelCollectorName" .) (include "strata.otelCollectorNamespace" .) (.Values.otelCollector.grpcPort | default 4317) -}}
{{- end -}}

{{- define "strata.otelGrpcEndpoint" -}}
{{- printf "http://%s" (include "strata.otelGrpcHostPort" .) -}}
{{- end -}}

{{- define "strata.otelTracesEndpoint" -}}
{{- printf "http://%s.%s.svc.cluster.local:%v/v1/traces" (include "strata.otelCollectorName" .) (include "strata.otelCollectorNamespace" .) (.Values.otelCollector.httpPort | default 4318) -}}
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
Whether the post-install Job should seed the default access policy when the
store does not already contain one. Defaults to true, including for releases
upgraded with --reuse-values where the access key may not be present.
*/}}
{{- define "strata.seedDefaultAccessPolicy" -}}
{{- $access := default dict .Values.access -}}
{{- if hasKey $access "seedDefaultPolicy" -}}
{{- if $access.seedDefaultPolicy -}}true{{- else -}}false{{- end -}}
{{- else -}}true{{- end -}}
{{- end -}}

{{/*
partitionBundle renders a ConfigMap that contains one Guardian partition bundle:
config.hcl, intent.hcl, and payload.yaml. Partition definitions use Terraform/HCL
syntax; Helm remains the values renderer and Kubernetes manifest packager while
Guardian owns the applied resources.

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
{{- $poolSetEnabled := and $root.Values.atlas.enabled $root.Values.atlas.defaultPoolSet.enabled $root.Values.atlas.defaultPoolSet.bindPartitions -}}
{{- $poolSet := $root.Values.atlas.defaultPoolSet.name | default "default" -}}
{{- $homePool := $root.Values.atlas.defaultPoolSet.homePool | default $root.Values.atlas.pool | default "aws-eu" -}}
{{- $pusherName := $root.Values.guardian.pusherName | default "k8s-main" -}}
{{- $clusterName := $root.Values.guardian.clusterName | default "prod-aws-eu-1" -}}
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
  config.hcl: |
    partition {{ $name | quote }} {
      metadata {
        labels = {
          role = {{ $role | quote }}
        }
      }
      deletion_policy = "destroy"
      reconciliation {
        mode     = "auto"
        interval = "1m"
      }
      sets = ["Core SRE"]
      labels = {
        stack      = "k8s"
        component  = {{ $name | quote }}
        topology   = "kubernetes"
        managedBy  = "guardian"
      }
      defaults {
        probes {
          enabled        = true
          allow_external = true
        }
{{- if $poolSetEnabled }}
        capacity {
          pool_set                = {{ $poolSet | quote }}
          home_pool               = {{ $homePool | quote }}
          strategy                = {{ $root.Values.atlas.defaultPoolSet.strategy | default "locality-first-waterfall" | quote }}
          min_warm_per_spill_pool = {{ $root.Values.atlas.defaultPoolSet.minWarmPerSpillPool | default 0 }}
          max_hourly_spend_usd    = {{ $root.Values.atlas.defaultPoolSet.maxHourlySpendUsd | default 0 }}
          version_skew_policy     = {{ $root.Values.atlas.defaultPoolSet.versionSkewPolicy | default "strict" | quote }}
        }
{{- end }}
      }
    }
  intent.hcl: |
    intent "platform" {
      intent_type = "standard"
{{- if not $poolSetEnabled }}
      target_pusher = {{ $pusherName | quote }}
{{- end }}
      locked = false
      target {
{{- if not $poolSetEnabled }}
        cluster = {{ $clusterName | quote }}
{{- end }}
        namespace = {{ $namespace | quote }}
      }
      asset "payload" {
        type = "K8sResource"
        payload = {
          k8s = "/partitions/{{ $name }}/payloads/platform.yaml"
        }
        properties = {
          namespace = {{ $payloadNamespace | quote }}
        }
      }
{{- range $probe := .probes }}
      asset "{{ $probe.name }}-health" {
        type       = "Probe"
        depends_on = ["payload"]
        properties = {
          type = {{ $probe.type | quote }}
{{- if eq $probe.type "http" }}
          url = {{ $probe.url | quote }}
{{- else }}
          address = {{ $probe.address | quote }}
          port    = {{ $probe.port }}
{{- end }}
          interval = "30s"
          timeout  = "3s"
          retries  = 2
        }
      }
{{- end }}
    }
  payload.yaml: |
{{ tpl ($root.Files.Get (printf "files/partitions/%s.yaml" $name)) $root | indent 4 }}
{{- end -}}
