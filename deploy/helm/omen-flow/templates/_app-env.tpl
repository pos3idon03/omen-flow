{{/* The settings of the backend and the worker: x-backend-env and deploy/env/backend.env of docker-compose.yml. */}}
{{- define "omen.appEnv" -}}
- name: APP_ENV
  value: production
- name: ENFORCE_AUTH
  value: "true"
- name: HOME
  value: /tmp
- name: AUTH_GATEWAY_URL
  value: http://auth-gateway:8100
- name: SUPABASE_URL
  value: http://supabase-gateway:8000
# The gateway in front of PostgREST ignores these, but the client wants something like a JWT.
- name: SUPABASE_KEY
  value: local.dev.key
- name: SUPABASE_SERVICE_ROLE_KEY
  value: local.dev.key
- name: FRONTEND_URL
  value: {{ .Values.urls.builder | quote }}
- name: CHAT_FRONTEND_URL
  value: {{ .Values.urls.chat | quote }}
- name: WEBHOOK_BASE_URL
  value: {{ printf "%s/api" (trimSuffix "/" .Values.urls.builder) | quote }}
- name: CORS_ORIGINS
  value: {{ .Values.auth.corsOrigins | quote }}
- name: ALLOWED_PRIVATE_HOSTS
  value: {{ .Values.app.allowedPrivateHosts | quote }}
- name: SANDBOX_NETWORK
  value: {{ .Values.app.sandboxNetwork | quote }}
- name: DOCUMENTS_READER_URL
  value: http://documents-reader:8030
- name: OLLAMA_API_BASE
  value: http://ollama:11434
- name: PHOENIX_ENABLED
  value: {{ .Values.phoenix.enabled | quote }}
- name: NEO4J_USER
  value: {{ .Values.neo4j.user | quote }}
- name: REDIS_URL
  value: {{ printf "redis://%s:%v/0" (include "omen.redisHost" .) (include "omen.redisPort" .) | quote }}
{{- range $key := list "JWT_SECRET" "ENCRYPTION_KEY" "AUTH_SERVICE_KEY" "MCP_INTERNAL_API_KEY" "SANDBOX_API_KEY" "CRAWL4AI_API_TOKEN" "MCP_RUNNER_API_KEY" "REDIS_PASSWORD" "NEO4J_PASSWORD" }}
- name: {{ $key }}
  {{- include "omen.secretRef" (dict "root" $ "key" $key) | nindent 2 }}
{{- end }}
{{- if .Values.checkpointDb.enabled }}
- name: CHECKPOINT_DB_PASSWORD
  {{- include "omen.secretRef" (dict "root" . "key" "CHECKPOINT_DB_PASSWORD") | nindent 2 }}
- name: CHECKPOINT_DB_URI
  value: postgresql://checkpoint:$(CHECKPOINT_DB_PASSWORD)@checkpoint-db:5432/checkpoints
{{- else if .Values.checkpointDb.external.database }}
- name: APP_DB_PASSWORD
  {{- include "omen.secretRef" (dict "root" . "key" "APP_DB_PASSWORD") | nindent 2 }}
- name: CHECKPOINT_DB_URI
  value: {{ printf "postgresql://%s:$(APP_DB_PASSWORD)@%s:%s/%s" .Values.appDb.user (include "omen.appDbHost" .) (include "omen.appDbPort" . | toString) .Values.checkpointDb.external.database | quote }}
{{- else }}
- name: CHECKPOINT_DB_URI
  {{- include "omen.secretRef" (dict "root" . "key" "CHECKPOINT_DB_URI") | nindent 2 }}
{{- end }}
{{- range $name, $value := .Values.app.env }}
- name: {{ $name }}
  value: {{ $value | quote }}
{{- end }}
{{- end }}

{{- define "omen.appEnvFrom" -}}
{{- with .Values.app.envFromSecrets }}
envFrom:
  {{- range . }}
  - secretRef:
      name: {{ . }}
  {{- end }}
{{- end }}
{{- end }}

{{/* The shared files: one claim, with the subfolders of the two volumes of docker-compose.yml. */}}
{{- define "omen.dataClaim" -}}
{{- default "data" .Values.persistence.data.existingClaim -}}
{{- end }}

{{/*
Makes the subfolders of the shared files as the user of the app: a subPath that the kubelet
makes itself can belong to root.
*/}}
{{- define "omen.prepareData" -}}
- name: prepare-data
  image: {{ include "omen.image" (dict "root" .root "name" "db-setup") }}
  imagePullPolicy: {{ .root.Values.image.pullPolicy }}
  command: ["sh", "-c", "mkdir -p /data/shared /data/files"]
  volumeMounts:
    - name: data
      mountPath: /data
  {{- include "omen.containerSecurity" . | nindent 2 }}
  resources:
    requests: {cpu: 10m, memory: 16Mi}
    limits: {memory: 64Mi}
{{- end }}
