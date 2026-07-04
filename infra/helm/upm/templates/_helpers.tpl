{{- define "upm.fullname" -}}
{{- printf "%s" .Release.Name | trunc 53 | trimSuffix "-" -}}
{{- end -}}

{{- define "upm.labels" -}}
app.kubernetes.io/name: upm
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "upm.secretName" -}}
{{- if .Values.secrets.existingSecret -}}
{{- .Values.secrets.existingSecret -}}
{{- else -}}
{{- printf "%s-secrets" (include "upm.fullname" .) -}}
{{- end -}}
{{- end -}}

{{- define "upm.databaseUrl" -}}
{{- if .Values.postgresql.enabled -}}
postgresql+psycopg://{{ .Values.postgresql.username }}:{{ .Values.secrets.postgresPassword }}@{{ include "upm.fullname" . }}-postgres:5432/{{ .Values.postgresql.database }}
{{- else -}}
{{- required "postgresql.externalUrl is required when postgresql.enabled=false" .Values.postgresql.externalUrl -}}
{{- end -}}
{{- end -}}

{{- define "upm.redisUrl" -}}
{{- if .Values.redis.enabled -}}
redis://{{ include "upm.fullname" . }}-redis:6379/0
{{- else -}}
{{- required "redis.externalUrl is required when redis.enabled=false" .Values.redis.externalUrl -}}
{{- end -}}
{{- end -}}

{{- define "upm.clickhouseHost" -}}
{{- if .Values.clickhouse.enabled -}}
{{ include "upm.fullname" . }}-clickhouse
{{- else -}}
{{- .Values.clickhouse.externalHost -}}
{{- end -}}
{{- end -}}

{{/* Env for every python workload: ConfigMap + Secret. */}}
{{- define "upm.envFrom" -}}
envFrom:
  - configMapRef:
      name: {{ include "upm.fullname" . }}-config
  - secretRef:
      name: {{ include "upm.secretName" . }}
{{- end -}}

{{/* Shared /data volume (landing, uploads, exports, backups). */}}
{{- define "upm.dataVolume" -}}
- name: data
  persistentVolumeClaim:
    claimName: {{ include "upm.fullname" . }}-data
{{- end -}}
