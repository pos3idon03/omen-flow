{{/* Labels of every object. */}}
{{- define "omen.labels" -}}
app.kubernetes.io/name: omen-flow
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end }}

{{/* The labels that select the pods of one component: omen.selector (dict "root" $ "component" "redis"). */}}
{{- define "omen.selector" -}}
app.kubernetes.io/name: omen-flow
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{/* Labels of an object of one component. */}}
{{- define "omen.componentLabels" -}}
{{ include "omen.labels" .root }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{/* An image of this repository: omen.image (dict "root" $ "name" "backend"). */}}
{{- define "omen.image" -}}
{{- $v := .root.Values.image -}}
{{- printf "%s/omen-flow-%s:%s" (trimSuffix "/" $v.registry) .name (default .root.Chart.AppVersion $v.tag) -}}
{{- end }}

{{- define "omen.secretName" -}}
{{- default (printf "%s-secrets" .Release.Name) .Values.secrets.existingSecret -}}
{{- end }}

{{/* A key of the Secret, as the value of an env entry. */}}
{{- define "omen.secretRef" -}}
valueFrom:
  secretKeyRef:
    name: {{ include "omen.secretName" .root }}
    key: {{ .key }}
{{- end }}

{{/*
The security context of a pod: omen.podSecurity (dict "root" $ "user" 999).
On OpenShift the SCC chooses the user and the group of the volumes, so only what it allows is set.
*/}}
{{- define "omen.podSecurity" -}}
securityContext:
  runAsNonRoot: true
  seccompProfile:
    type: RuntimeDefault
  {{- if not .root.Values.openshift.enabled }}
  runAsUser: {{ .user }}
  runAsGroup: {{ default 0 .group }}
  fsGroup: {{ default .user .fsGroup }}
  fsGroupChangePolicy: OnRootMismatch
  {{- end }}
{{- end }}

{{/* The security context of a container: no root, no new privileges, no capabilities. */}}
{{- define "omen.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  capabilities:
    drop: [ALL]
{{- end }}

{{- define "omen.imagePullSecrets" -}}
{{- with .Values.imagePullSecrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{/* Where the app database is. */}}
{{- define "omen.appDbHost" -}}
{{- if .Values.appDb.enabled }}app-db{{ else }}{{ required "appDb.external.host is required when appDb.enabled is false" .Values.appDb.external.host }}{{ end -}}
{{- end }}
{{- define "omen.appDbPort" -}}
{{- if .Values.appDb.enabled }}5432{{ else }}{{ .Values.appDb.external.port }}{{ end -}}
{{- end }}

{{- define "omen.redisHost" -}}
{{- if .Values.redis.enabled }}redis{{ else }}{{ required "redis.external.host is required when redis.enabled is false" .Values.redis.external.host }}{{ end -}}
{{- end }}
{{- define "omen.redisPort" -}}
{{- if .Values.redis.enabled }}6379{{ else }}{{ .Values.redis.external.port }}{{ end -}}
{{- end }}

{{/*
An init container that waits until the app database holds every migration of this
version (deploy/db/wait.sh), while the setup job is at work. As the login of PostgREST.
*/}}
{{- define "omen.waitForDatabase" -}}
- name: wait-for-database
  image: {{ include "omen.image" (dict "root" .root "name" "db-setup") }}
  imagePullPolicy: {{ .root.Values.image.pullPolicy }}
  command: ["sh", "/deploy/wait.sh"]
  env:
    - name: PGHOST
      value: {{ include "omen.appDbHost" .root | quote }}
    - name: PGPORT
      value: {{ include "omen.appDbPort" .root | quote }}
    - name: PGDATABASE
      value: {{ .root.Values.appDb.database | quote }}
    - name: PGUSER
      value: authenticator
    - name: PGPASSWORD
      {{- include "omen.secretRef" (dict "root" .root "key" "APP_DB_AUTHENTICATOR_PASSWORD") | nindent 6 }}
  {{- include "omen.containerSecurity" . | nindent 2 }}
  resources:
    requests: {cpu: 10m, memory: 32Mi}
    limits: {memory: 64Mi}
{{- end }}

{{/* Restarts the pods when the Secret of the chart changes. */}}
{{- define "omen.secretChecksum" -}}
{{- if not .Values.secrets.existingSecret }}
checksum/secret: {{ include (print .Template.BasePath "/secret.yaml") . | sha256sum | trunc 16 | quote }}
{{- end }}
{{- end }}

{{/* A PersistentVolumeClaim: omen.pvc (dict "root" $ "name" "avatars" "component" "auth-gateway" "p" .Values.authGateway.persistence). */}}
{{- define "omen.pvc" -}}
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: {{ .name }}
  labels:
    {{- include "omen.componentLabels" . | nindent 4 }}
  annotations:
    helm.sh/resource-policy: keep
spec:
  accessModes: [{{ default "ReadWriteOnce" .p.accessMode }}]
  {{- with .p.storageClass }}
  storageClassName: {{ . | quote }}
  {{- end }}
  resources:
    requests:
      storage: {{ .p.size }}
{{- end }}

{{/* The volume claim template of a StatefulSet. */}}
{{- define "omen.claimTemplate" -}}
volumeClaimTemplates:
  - metadata:
      name: data
    spec:
      accessModes: [ReadWriteOnce]
      {{- with .storageClass }}
      storageClassName: {{ . | quote }}
      {{- end }}
      resources:
        requests:
          storage: {{ .size }}
{{- end }}
