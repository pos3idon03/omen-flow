#Expose public URL of the backend
ngrok http http://host.docker.internal:8000

#Backend build
docker-compose up --build -d workflow-builder-backend
docker-compose restart workflow-builder-backend

#Frontend build
docker-compose up --build -d workflow-builder-frontend

# Human-in-the-loop (Approver / Clarifier) and persistent memory: set CHECKPOINT_DB_URI to a Postgres connection string.
# Example: CHECKPOINT_DB_URI=postgresql://user:pass@host:5432/db (same Postgres as app DB is fine).
# Without it you will see "No checkpointer set" and interrupts will not appear in chat.
# If connecting from Docker to Supabase times out, set CHECKPOINT_CONNECT_TIMEOUT=30 (seconds) and ensure the container can reach the DB (network/firewall). The backend retries up to 3 times.