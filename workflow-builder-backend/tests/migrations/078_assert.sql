-- Assertions after 078. Usage: psql -v with_fixture=0|1 -f 078_assert.sql
\set ON_ERROR_STOP 1

-- Structure (both passes).
DO $$
BEGIN
  ASSERT to_regclass('public.triggers') IS NULL, 'triggers still exists';
  ASSERT to_regclass('public.user_nango_connections') IS NULL, 'user_nango_connections still exists';
  ASSERT to_regclass('public.user_oauth_tokens') IS NULL, 'user_oauth_tokens still exists';
  ASSERT to_regclass('public.run_origins') IS NOT NULL, 'run_origins missing';
  ASSERT NOT EXISTS (SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='trigger_channels' AND column_name='watch_expiration'),
    'watch_expiration still exists';
  ASSERT EXISTS (SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='trigger_channels' AND column_name='watch_resource'),
    'watch_resource must stay';
  ASSERT (SELECT relrowsecurity FROM pg_class WHERE oid='public.run_origins'::regclass), 'RLS off';
  ASSERT (SELECT count(*) FROM pg_policies WHERE schemaname='public' AND tablename='run_origins') = 4,
    'run_origins needs 4 policies';
  ASSERT (SELECT array_agg(cmd ORDER BY cmd) FROM pg_policies WHERE tablename='run_origins')
       = (SELECT array_agg(cmd ORDER BY cmd) FROM pg_policies WHERE tablename='pending_interrupts'),
    'policies differ from pending_interrupts';
  ASSERT (SELECT count(*) FROM information_schema.role_table_grants
          WHERE table_schema='public' AND table_name='run_origins'
            AND grantee IN ('anon','authenticated','service_role') AND privilege_type='DELETE') = 3,
    'grants missing';
  ASSERT (SELECT confdeltype FROM pg_constraint WHERE conrelid='public.run_origins'::regclass
          AND confrelid='public.workflows'::regclass) = 'c', 'workflow_id must cascade';
  ASSERT (SELECT confdeltype FROM pg_constraint WHERE conrelid='public.run_origins'::regclass
          AND confrelid='public.trigger_channels'::regclass) = 'c', 'channel_id must cascade';
  ASSERT (SELECT count(*) FROM public.tools WHERE tool_type='nango'
             OR source_tool LIKE 'nango\_%' ) = 0, 'nango tools remain';
  -- Migration 055 inserts this one itself, so it is there without a fixture too.
  ASSERT NOT EXISTS (SELECT 1 FROM public.tools WHERE source_tool = 'linkedin_toolkit'), 'linkedin tool remains';
  ASSERT NOT EXISTS (SELECT 1 FROM public.nodes WHERE node_type='trigger'
             AND config->>'trigger_service' IN ('gmail','outlook','whatsapp','google_calendar')),
    'removed trigger nodes remain';
  ASSERT NOT EXISTS (SELECT 1 FROM public.workflows w WHERE NOT EXISTS (
      SELECT 1 FROM public.nodes n WHERE n.workflow_id=w.id AND n.node_type='trigger'
      AND n.config->>'trigger_service'='chat')), 'workflow without chat trigger';
  -- slack must be storable (no CHECK on channel_type / trigger_service)
  INSERT INTO public.trigger_channels (channel_type, name) VALUES ('slack', 'probe');
  DELETE FROM public.trigger_channels WHERE name = 'probe';
END $$;

\if :with_fixture
DO $$
DECLARE a uuid := 'a0000000-0000-0000-0000-00000000000a';
        b uuid := 'b0000000-0000-0000-0000-00000000000b';
BEGIN
  -- Workflow A: exactly one trigger node, chat; agent remains; old edge gone.
  ASSERT (SELECT count(*) FROM public.nodes WHERE workflow_id=a AND node_type='trigger') = 1, 'A: trigger count';
  ASSERT (SELECT config->>'trigger_service' FROM public.nodes WHERE workflow_id=a AND node_type='trigger') = 'chat', 'A: not chat';
  ASSERT EXISTS (SELECT 1 FROM public.nodes WHERE id='a1000000-0000-0000-0000-000000000002'), 'A: agent lost';
  ASSERT (SELECT count(*) FROM public.edges WHERE workflow_id=a) = 0, 'A: edge should cascade';

  -- Workflow B: chat kept (no second chat node), telegram kept, outlook gone, agent kept.
  ASSERT (SELECT count(*) FROM public.nodes WHERE workflow_id=b AND config->>'trigger_service'='chat') = 1, 'B: chat count';
  ASSERT (SELECT count(*) FROM public.nodes WHERE workflow_id=b AND config->>'trigger_service'='telegram') = 1, 'B: telegram lost';
  ASSERT (SELECT count(*) FROM public.nodes WHERE workflow_id=b AND config->>'trigger_service'='outlook') = 0, 'B: outlook remains';
  ASSERT (SELECT count(*) FROM public.nodes WHERE workflow_id=b) = 3, 'B: node count';
  ASSERT (SELECT count(*) FROM public.edges WHERE workflow_id=b) = 1, 'B: edge count';
  ASSERT EXISTS (SELECT 1 FROM public.edges WHERE id='b2000000-0000-0000-0000-000000000001'), 'B: telegram edge lost';

  -- Workflow C gained exactly one chat trigger.
  ASSERT (SELECT count(*) FROM public.nodes WHERE workflow_id='c0000000-0000-0000-0000-00000000000c' AND node_type='trigger') = 1, 'C: trigger';

  -- Tools: only searxng, the null-source custom MCP and the look-alike remain.
  ASSERT (SELECT array_agg(id::text ORDER BY id) FROM public.tools WHERE id::text LIKE 'd0000000%') = ARRAY[
     'd0000000-0000-0000-0000-000000000003','d0000000-0000-0000-0000-000000000004',
     'd0000000-0000-0000-0000-000000000006'], 'tools remaining wrong';
  ASSERT EXISTS (SELECT 1 FROM public.tools WHERE name LIKE '%stripe%' AND source_tool IS NULL), 'custom stripe MCP deleted';

  -- Tool memories: removed tool's deleted, the kept tool's retained.
  ASSERT (SELECT array_agg(id::text) FROM public.workflow_memories) = ARRAY['e0000000-0000-0000-0000-000000000002'], 'memories wrong';

  -- Channels.
  ASSERT NOT EXISTS (SELECT 1 FROM public.trigger_channels WHERE channel_type='gmail'), 'gmail channel remains';
  ASSERT (SELECT count(*) FROM public.trigger_channels WHERE channel_type='telegram' AND is_active) = 0, 'telegram active';
  ASSERT (SELECT count(*) FROM public.trigger_channels WHERE channel_type='telegram') = 2, 'telegram rows lost';
  ASSERT NOT EXISTS (SELECT 1 FROM public.trigger_channels WHERE channel_type='telegram' AND config ? 'bot_token'), 'bot_token remains';
  ASSERT (SELECT config->>'webhook' FROM public.trigger_channels WHERE id='10000000-0000-0000-0000-000000000002') = 'x', 'other config lost';
  ASSERT (SELECT user_id FROM public.trigger_channels WHERE id='10000000-0000-0000-0000-000000000003') IS NOT NULL, 'owner lost';
  ASSERT (SELECT watch_resource FROM public.trigger_channels WHERE id='10000000-0000-0000-0000-000000000002') = 'wr', 'watch_resource lost';
  ASSERT (SELECT is_active FROM public.trigger_channels WHERE channel_type='slack'), 'slack channel touched';

  -- Logs keep their rows; transient rows of removed channels are gone.
  ASSERT (SELECT channel_id FROM public.routing_logs WHERE id='20000000-0000-0000-0000-000000000001') IS NULL, 'routing log not kept/nulled';
  ASSERT (SELECT count(*) FROM public.logger_activity WHERE id='30000000-0000-0000-0000-000000000001'
           AND channel_id IS NULL AND node_id IS NULL) = 1, 'activity row not kept';
  ASSERT (SELECT count(*) FROM public.pending_interrupts) = 0, 'pending_interrupts not cascaded';
END $$;
\endif
