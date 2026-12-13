-- Who started a workflow or agent conversation. Only that person and
-- administrators may read, continue or stop it; the backend checks this.
-- Safe to repeat; needs no outer transaction (migrate.sh wraps it in one,
-- run-migrations.sh runs it statement by statement).
--
-- thread_id is the natural key and the primary key: ids are 'thread_<hex>' or
-- were given by the client, and the backend claims one with
-- INSERT ... ON CONFLICT DO NOTHING, then reads it back, so two people can
-- never both own it. That key also serves the lookup by id on every request.
-- user_id is the id from the sign-in token. It is text, not uuid: it is not
-- always a uuid (for example 'dev-local-user'). NULL means nobody's (a shared
-- bot or a schedule started it); only administrators may see such a thread.
-- No foreign keys: threads live in other stores. No further index: the only
-- planned scan is a cleanup that deletes rows older than a date, which is rare
-- and not worth the write cost of an index on created_at.
CREATE TABLE IF NOT EXISTS public.conversation_owners (
    thread_id  text PRIMARY KEY,
    user_id    text,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- The backend reaches the database as service_role (PostgREST runs as
-- service_role in both Compose files; Supabase needs the service_role key).
-- Nobody else may read who owns what. The default privileges of the local
-- database grant anon and authenticated everything on a new table, so take
-- that back. RLS without policies is the second lock; service_role bypasses it.
ALTER TABLE public.conversation_owners ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.conversation_owners FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.conversation_owners TO service_role;

NOTIFY pgrst, 'reload schema';
