-- OAuth for MCP servers reached over 'http' or 'sse': tools.auth_method may now be 'oauth'
-- (the column has no CHECK, so nothing to extend). Each person connects their own account.
--
-- On tools, '' means none: oauth_client_id and oauth_client_secret are what the builder
-- entered, oauth_scopes is space separated, and oauth_client is the client the backend
-- registered itself (RFC 7591) when no client id was given. oauth_client_secret and
-- oauth_client are encrypted by the backend: the database cannot read them.
--
-- tool_oauth_connections holds one person's tokens for one tool, as encrypted JSON.
-- expires_at is NULL when the provider gave no expiry. Removing the tool or the person
-- removes the connection: a token is useless without either.
-- The primary key serves the lookup by tool and person; the index on user_id serves
-- "my connections" and deleting a person.
--
-- Safe to repeat. deployment/scripts/schema_backend.sql holds the same statements.
-- Locks tools until it is done; the table has one row per tool, so only for a moment.
ALTER TABLE public.tools
    ADD COLUMN IF NOT EXISTS oauth_client_id     text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS oauth_client_secret text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS oauth_scopes        text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS oauth_client        text NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS public.tool_oauth_connections (
    tool_id    uuid NOT NULL REFERENCES public.tools(id) ON DELETE CASCADE,
    user_id    uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    tokens     text NOT NULL,
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tool_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_tool_oauth_connections_user_id
    ON public.tool_oauth_connections(user_id);

-- A scheduled run acts with the account of whoever saved the schedule. With a tool that signs in per
-- person it runs only the workflow that person saved: this is a hash of the workflow and its tools then.
-- '' for schedules saved before: such a workflow does not run until its schedule is saved again.
ALTER TABLE public.workflow_schedules ADD COLUMN IF NOT EXISTS workflow_fingerprint text NOT NULL DEFAULT '';

NOTIFY pgrst, 'reload schema';
