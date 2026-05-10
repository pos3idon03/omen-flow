-- ============================================================
-- Add permissive RLS policies for tables that have RLS enabled
-- but no policies defined (resulting in blocked Data API access).
-- These tables hold shared application data (not per-user),
-- so all roles may read/write freely via the Data API.
-- The backend uses a secret key that bypasses RLS, but these
-- policies ensure consistency and future-proof the setup.
-- ============================================================

-- ---- chat_conversations ----

DROP POLICY IF EXISTS "chat_conversations_select_all" ON public.chat_conversations;
CREATE POLICY "chat_conversations_select_all"
    ON public.chat_conversations FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "chat_conversations_insert_all" ON public.chat_conversations;
CREATE POLICY "chat_conversations_insert_all"
    ON public.chat_conversations FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "chat_conversations_update_all" ON public.chat_conversations;
CREATE POLICY "chat_conversations_update_all"
    ON public.chat_conversations FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "chat_conversations_delete_all" ON public.chat_conversations;
CREATE POLICY "chat_conversations_delete_all"
    ON public.chat_conversations FOR DELETE
    USING (true);

-- ---- chat_messages ----

DROP POLICY IF EXISTS "chat_messages_select_all" ON public.chat_messages;
CREATE POLICY "chat_messages_select_all"
    ON public.chat_messages FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "chat_messages_insert_all" ON public.chat_messages;
CREATE POLICY "chat_messages_insert_all"
    ON public.chat_messages FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "chat_messages_update_all" ON public.chat_messages;
CREATE POLICY "chat_messages_update_all"
    ON public.chat_messages FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "chat_messages_delete_all" ON public.chat_messages;
CREATE POLICY "chat_messages_delete_all"
    ON public.chat_messages FOR DELETE
    USING (true);

-- ---- edges ----

DROP POLICY IF EXISTS "edges_select_all" ON public.edges;
CREATE POLICY "edges_select_all"
    ON public.edges FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "edges_insert_all" ON public.edges;
CREATE POLICY "edges_insert_all"
    ON public.edges FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "edges_update_all" ON public.edges;
CREATE POLICY "edges_update_all"
    ON public.edges FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "edges_delete_all" ON public.edges;
CREATE POLICY "edges_delete_all"
    ON public.edges FOR DELETE
    USING (true);

-- ---- nodes ----

DROP POLICY IF EXISTS "nodes_select_all" ON public.nodes;
CREATE POLICY "nodes_select_all"
    ON public.nodes FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "nodes_insert_all" ON public.nodes;
CREATE POLICY "nodes_insert_all"
    ON public.nodes FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "nodes_update_all" ON public.nodes;
CREATE POLICY "nodes_update_all"
    ON public.nodes FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "nodes_delete_all" ON public.nodes;
CREATE POLICY "nodes_delete_all"
    ON public.nodes FOR DELETE
    USING (true);

-- ---- routing_logs ----

DROP POLICY IF EXISTS "routing_logs_select_all" ON public.routing_logs;
CREATE POLICY "routing_logs_select_all"
    ON public.routing_logs FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "routing_logs_insert_all" ON public.routing_logs;
CREATE POLICY "routing_logs_insert_all"
    ON public.routing_logs FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "routing_logs_update_all" ON public.routing_logs;
CREATE POLICY "routing_logs_update_all"
    ON public.routing_logs FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "routing_logs_delete_all" ON public.routing_logs;
CREATE POLICY "routing_logs_delete_all"
    ON public.routing_logs FOR DELETE
    USING (true);

-- ---- trigger_channels ----

DROP POLICY IF EXISTS "trigger_channels_select_all" ON public.trigger_channels;
CREATE POLICY "trigger_channels_select_all"
    ON public.trigger_channels FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "trigger_channels_insert_all" ON public.trigger_channels;
CREATE POLICY "trigger_channels_insert_all"
    ON public.trigger_channels FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "trigger_channels_update_all" ON public.trigger_channels;
CREATE POLICY "trigger_channels_update_all"
    ON public.trigger_channels FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "trigger_channels_delete_all" ON public.trigger_channels;
CREATE POLICY "trigger_channels_delete_all"
    ON public.trigger_channels FOR DELETE
    USING (true);

-- ---- triggers ----

DROP POLICY IF EXISTS "triggers_select_all" ON public.triggers;
CREATE POLICY "triggers_select_all"
    ON public.triggers FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "triggers_insert_all" ON public.triggers;
CREATE POLICY "triggers_insert_all"
    ON public.triggers FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "triggers_update_all" ON public.triggers;
CREATE POLICY "triggers_update_all"
    ON public.triggers FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "triggers_delete_all" ON public.triggers;
CREATE POLICY "triggers_delete_all"
    ON public.triggers FOR DELETE
    USING (true);

-- ---- workflows ----

DROP POLICY IF EXISTS "workflows_select_all" ON public.workflows;
CREATE POLICY "workflows_select_all"
    ON public.workflows FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "workflows_insert_all" ON public.workflows;
CREATE POLICY "workflows_insert_all"
    ON public.workflows FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "workflows_update_all" ON public.workflows;
CREATE POLICY "workflows_update_all"
    ON public.workflows FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "workflows_delete_all" ON public.workflows;
CREATE POLICY "workflows_delete_all"
    ON public.workflows FOR DELETE
    USING (true);

NOTIFY pgrst, 'reload schema';
