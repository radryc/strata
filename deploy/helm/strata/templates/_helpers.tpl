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
