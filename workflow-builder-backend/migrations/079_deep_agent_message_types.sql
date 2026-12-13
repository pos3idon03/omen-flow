-- Accept the closing message of a deep-agent plan ('execution_done').
-- 067 allowed only the first four values, so that insert was refused and the
-- conversation had no closing message when it was opened again.
--
-- One statement, so the table is never without its check, also when this file is
-- applied by hand outside a transaction (deploy/db/migrate.sh uses one). It can
-- be repeated, and does nothing where the table does not exist.
ALTER TABLE IF EXISTS public.deep_agent_messages
    DROP CONSTRAINT IF EXISTS deep_agent_messages_message_type_check,
    ADD CONSTRAINT deep_agent_messages_message_type_check
        CHECK (message_type IN ('message', 'plan', 'plan_feedback', 'step_result', 'execution_done'));

-- Notify PostgREST to refresh its schema cache
NOTIFY pgrst, 'reload schema';
