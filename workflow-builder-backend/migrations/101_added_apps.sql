-- Added apps: connected apps that an admin has added from Composio's list, without a deployment. The apps that we have
-- checked ourselves have their actions in the code; an added app has them here, as Composio gave them when the admin
-- saved. So running an agent never asks Composio what an action looks like.
--
-- One row for each added app, next to its row of tools, which says that it is on and which actions were chosen.
-- version is the version at Composio that the actions were read from. actions is a list of
-- {"slug", "label", "kind", "description", "input_schema"}, the chosen ones only: an action that is not in it does not
-- exist for an agent. kind is 'reads' or 'always_asks'. Nobody has checked these apps, so the 'writes' of the checked
-- ones, where a builder may switch the approval off, is refused here too.
--
-- listed is {"slug", "label", "kind"} of the same actions, written by the backend together with actions. It is for
-- showing only: pages that everybody opens need the names, not up to 300,000 characters of descriptions and schemas for
-- each app. What an agent may do is always read from actions, never from listed.
--
-- Safe to repeat. deployment/scripts/schema_backend.sql holds the same statements.
-- Locks tools against writing until it is done, for the foreign key; the new table is empty, so only for a moment.
-- To undo: DELETE FROM public.tools WHERE id IN (SELECT tool_id FROM public.composio_added_apps);
--   DROP TABLE public.composio_added_apps;
-- The DELETE turns the added apps off and queues the accounts of their people for removal at Composio. Without it they
-- stay in the list as apps without any action.
CREATE TABLE IF NOT EXISTS public.composio_added_apps (
    tool_id    uuid PRIMARY KEY REFERENCES public.tools(id) ON DELETE CASCADE,
    version    text NOT NULL CHECK (version <> ''),
    actions    jsonb NOT NULL,
    listed     jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT composio_added_apps_actions_check CHECK (jsonb_typeof(actions) = 'array'),
    -- Also refuses an action without a kind.
    CONSTRAINT composio_added_apps_kind_check CHECK (
        NOT jsonb_path_exists(actions, '$[*] ? (!(@.kind == "reads" || @.kind == "always_asks"))')),
    -- CASE, because jsonb_array_length fails with another error on what is not a list.
    CONSTRAINT composio_added_apps_listed_check CHECK (
        CASE WHEN jsonb_typeof(actions) = 'array' AND jsonb_typeof(listed) = 'array'
             THEN jsonb_array_length(listed) = jsonb_array_length(actions) ELSE false END),
    CONSTRAINT composio_added_apps_listed_kind_check CHECK (
        NOT jsonb_path_exists(listed, '$[*] ? (!(@.kind == "reads" || @.kind == "always_asks"))'))
);

-- Only the backend reads and writes this, as service_role: see 100.
ALTER TABLE public.composio_added_apps ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.composio_added_apps FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.composio_added_apps TO service_role;

NOTIFY pgrst, 'reload schema';
