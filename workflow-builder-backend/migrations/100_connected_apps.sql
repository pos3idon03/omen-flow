-- Connected apps: apps such as Gmail and Slack, reached through Composio. tools.auth_method may now be 'composio'
-- (the column has no CHECK, so nothing to extend).
--
-- An app that an admin has turned on is a row of tools. composio_toolkit is its name at Composio, NULL for every other
-- tool, composio_auth_config_id the sign-in settings made for it there, and composio_actions the list of actions that
-- agents may use.
--
-- composio_connections holds which account of one app a person has connected, by its id at Composio. Composio keeps
-- the tokens. The id is encrypted by the backend: the database cannot read it. status is 'pending' until the person
-- has come back from the sign-in, and 'expired' when the access has ended.
--
-- composio_removals: accounts that must still be removed at Composio. A trigger fills it, so that nothing is forgotten
-- when a person, an app or a connection is deleted, whatever deletes it. No foreign key: what it is about is gone.
--
-- system_settings: whether Composio keeps logs, as an admin has said ('' until then), who said it and when, and when a
-- sign-in was last completed as it should be.
--
-- Safe to repeat. deployment/scripts/schema_backend.sql holds the same statements.
-- Locks tools and system_settings until it is done; both are small, so only for a moment.
-- To undo: DROP TRIGGER forget_composio_connections ON auth.users;
--   DROP TABLE public.composio_connections, public.composio_removals;
--   DROP FUNCTION public.keep_composio_removal(), public.forget_composio_connections();
ALTER TABLE public.tools
    ADD COLUMN IF NOT EXISTS composio_toolkit        text,
    ADD COLUMN IF NOT EXISTS composio_auth_config_id text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS composio_actions        jsonb NOT NULL DEFAULT '[]'::jsonb;

-- Each app is there once.
CREATE UNIQUE INDEX IF NOT EXISTS tools_composio_toolkit_key
    ON public.tools (composio_toolkit) WHERE composio_toolkit IS NOT NULL;

ALTER TABLE public.system_settings
    ADD COLUMN IF NOT EXISTS composio_logs       text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS composio_logs_by    text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS composio_logs_at    timestamptz,
    ADD COLUMN IF NOT EXISTS composio_checked_at timestamptz;

CREATE TABLE IF NOT EXISTS public.composio_connections (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tool_id              uuid NOT NULL REFERENCES public.tools(id) ON DELETE CASCADE,
    user_id              uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    connected_account_id text NOT NULL,
    account_label        text NOT NULL DEFAULT '',
    status               text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'expired')),
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT composio_connections_tool_id_user_id_key UNIQUE (tool_id, user_id)
);

-- "My accounts", and deleting a person. The unique key serves the lookup by tool and person.
CREATE INDEX IF NOT EXISTS idx_composio_connections_user_id ON public.composio_connections (user_id);

CREATE TABLE IF NOT EXISTS public.composio_removals (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    connected_account_id text NOT NULL,
    attempts             integer NOT NULL DEFAULT 0,
    next_try_at          timestamptz NOT NULL DEFAULT now(),
    created_at           timestamptz NOT NULL DEFAULT now()
);

-- What is due: WHERE next_try_at <= now() ORDER BY next_try_at.
CREATE INDEX IF NOT EXISTS idx_composio_removals_next_try_at ON public.composio_removals (next_try_at);

-- SECURITY DEFINER: a person is deleted by the service of the accounts, whose database user may not write here.
CREATE OR REPLACE FUNCTION public.keep_composio_removal() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    INSERT INTO public.composio_removals (connected_account_id) VALUES (OLD.connected_account_id);
    RETURN OLD;
END $$;
REVOKE ALL ON FUNCTION public.keep_composio_removal() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS keep_composio_removal ON public.composio_connections;
CREATE TRIGGER keep_composio_removal AFTER DELETE ON public.composio_connections
    FOR EACH ROW EXECUTE FUNCTION public.keep_composio_removal();

-- deploy/db/migrate.sh drops the foreign keys to auth.users, so there the connections of a deleted person need this.
CREATE OR REPLACE FUNCTION public.forget_composio_connections() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    DELETE FROM public.composio_connections WHERE user_id = OLD.id;
    RETURN OLD;
END $$;
REVOKE ALL ON FUNCTION public.forget_composio_connections() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS forget_composio_connections ON auth.users;
CREATE TRIGGER forget_composio_connections AFTER DELETE ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.forget_composio_connections();

-- Only the backend reads and writes these: as service_role, which bypasses RLS. The default privileges of
-- the local database grant anon and authenticated everything on a new table, so take that back, as 080 does.
ALTER TABLE public.composio_connections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.composio_removals ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.composio_connections, public.composio_removals FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.composio_connections, public.composio_removals TO service_role;

NOTIFY pgrst, 'reload schema';
