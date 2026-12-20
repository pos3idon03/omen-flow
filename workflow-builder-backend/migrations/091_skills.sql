-- The library of skills: a SKILL.md (name, description, the other fields of its header, and its body) and the
-- other text files of its folder, by path, in files. The backend checks every rule of a skill before it saves
-- one (app/features/skills/package.py), so the database only holds what it needs to stay whole.
-- has_scripts is kept so that the list of skills needs no files. source says where a skill came from:
-- 'editor', 'upload' or 'github', and source_url is the GitHub folder of one that was imported.
-- Safe to repeat; needs no outer transaction (migrate.sh wraps it in one).
-- deployment/scripts/schema_backend.sql holds the same statements.
CREATE TABLE IF NOT EXISTS public.skills (
    id          uuid PRIMARY KEY,
    name        text NOT NULL CONSTRAINT skills_name_key UNIQUE,
    description text NOT NULL,
    body        text NOT NULL DEFAULT '',
    header      jsonb NOT NULL DEFAULT '{}',
    files       jsonb NOT NULL DEFAULT '{}',
    has_scripts boolean NOT NULL DEFAULT false,
    source      text NOT NULL CONSTRAINT skills_source_check CHECK (source IN ('editor', 'upload', 'github')),
    source_url  text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz
);

-- Only the backend reads and writes skills: it reaches the database as service_role, which bypasses RLS.
-- The default privileges of the local database grant anon and authenticated everything on a new table,
-- so take that back, as 080 does. RLS without policies is the second lock.
ALTER TABLE public.skills ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.skills FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.skills TO service_role;

NOTIFY pgrst, 'reload schema';
