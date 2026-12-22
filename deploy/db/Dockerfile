# The database job and the wait of the pods on Kubernetes (deploy/helm). Build it from the
# root of the repository:
#
#     docker build -f deploy/db/Dockerfile -t omen-flow-db-setup .
FROM pgvector/pgvector:pg16

COPY deploy/db/init/00-supabase-shim.sh deploy/db/migrate.sh deploy/db/setup.sh deploy/db/wait.sh /deploy/
COPY workflow-builder-backend/migrations /migrations

USER 999
ENTRYPOINT ["sh", "/deploy/setup.sh"]
