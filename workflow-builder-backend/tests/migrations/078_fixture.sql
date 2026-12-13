-- Old-data fixture, applied after 077 and before 078.
\set ON_ERROR_STOP 1
INSERT INTO public.workflows (id, name) VALUES
  ('a0000000-0000-0000-0000-00000000000a', 'A gmail only'),
  ('b0000000-0000-0000-0000-00000000000b', 'B chat and telegram'),
  ('c0000000-0000-0000-0000-00000000000c', 'C no triggers');

INSERT INTO public.nodes (id, workflow_id, node_type, name, config) VALUES
  ('a1000000-0000-0000-0000-000000000001', 'a0000000-0000-0000-0000-00000000000a', 'trigger', 'Gmail', '{"trigger_service":"gmail"}'),
  ('a1000000-0000-0000-0000-000000000002', 'a0000000-0000-0000-0000-00000000000a', 'agent',   'Agent', '{}'),
  ('b1000000-0000-0000-0000-000000000001', 'b0000000-0000-0000-0000-00000000000b', 'trigger', 'Chat',     '{"trigger_service":"chat"}'),
  ('b1000000-0000-0000-0000-000000000002', 'b0000000-0000-0000-0000-00000000000b', 'trigger', 'Telegram', '{"trigger_service":"telegram"}'),
  ('b1000000-0000-0000-0000-000000000003', 'b0000000-0000-0000-0000-00000000000b', 'trigger', 'Outlook',  '{"trigger_service":"outlook"}'),
  ('b1000000-0000-0000-0000-000000000004', 'b0000000-0000-0000-0000-00000000000b', 'agent',   'Agent',    '{}');

INSERT INTO public.edges (id, workflow_id, source_id, target_id) VALUES
  ('a2000000-0000-0000-0000-000000000001', 'a0000000-0000-0000-0000-00000000000a', 'a1000000-0000-0000-0000-000000000001', 'a1000000-0000-0000-0000-000000000002'),
  ('b2000000-0000-0000-0000-000000000001', 'b0000000-0000-0000-0000-00000000000b', 'b1000000-0000-0000-0000-000000000002', 'b1000000-0000-0000-0000-000000000004'),
  ('b2000000-0000-0000-0000-000000000002', 'b0000000-0000-0000-0000-00000000000b', 'b1000000-0000-0000-0000-000000000003', 'b1000000-0000-0000-0000-000000000004');

INSERT INTO public.tools (id, name, source_tool, tool_type) VALUES
  ('d0000000-0000-0000-0000-000000000001', 'Gmail send',        'nango_gmail_toolkit', 'nango'),
  ('d0000000-0000-0000-0000-000000000002', 'Tavily',            'tavily_search',       'mcp'),
  ('d0000000-0000-0000-0000-000000000003', 'SearXNG',           'searxng_search',      'mcp'),
  ('d0000000-0000-0000-0000-000000000004', 'My stripe helper',  NULL,                  'mcp'),
  ('d0000000-0000-0000-0000-000000000005', 'Nango by type only','something_else',      'nango'),
  ('d0000000-0000-0000-0000-000000000006', 'Nangoish custom',   'nangoXgmailXtoolkit', 'mcp');

INSERT INTO public.workflow_memories (id, org_id, workflow_id, memory_type, scope, content, tool_id) VALUES
  ('e0000000-0000-0000-0000-000000000001', 'org', NULL, 'lesson', 'tool', 'about gmail', 'd0000000-0000-0000-0000-000000000001'),
  ('e0000000-0000-0000-0000-000000000002', 'org', NULL, 'lesson', 'tool', 'about searxng', 'd0000000-0000-0000-0000-000000000003');

INSERT INTO auth.users (id, email) VALUES ('f0000000-0000-0000-0000-000000000001', 'u@local') ON CONFLICT DO NOTHING;

INSERT INTO public.trigger_channels (id, channel_type, name, config, is_active, user_id, watch_resource, watch_expiration) VALUES
  ('10000000-0000-0000-0000-000000000001', 'gmail',    'Gmail',   '{}', true, NULL, 'w', now()),
  ('10000000-0000-0000-0000-000000000002', 'telegram', 'Shared bot',   '{"bot_token":"123:SECRET","webhook":"x"}', true, NULL, 'wr', now()),
  ('10000000-0000-0000-0000-000000000003', 'telegram', 'Personal bot', '{"bot_token":"456:SECRET"}', true, 'f0000000-0000-0000-0000-000000000001', NULL, NULL),
  ('10000000-0000-0000-0000-000000000004', 'slack',    'Slack',   '{"x":1}', true, NULL, NULL, NULL);

INSERT INTO public.pending_interrupts (channel_id, channel_type, workflow_id, thread_id, sender_key)
  VALUES ('10000000-0000-0000-0000-000000000001', 'gmail', 'a', 't1', 's');
INSERT INTO public.routing_logs (id, channel_id, channel_type)
  VALUES ('20000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001', 'gmail');
INSERT INTO public.logger_activity (id, workflow_id, thread_id, channel_id, node_id, event_type)
  VALUES ('30000000-0000-0000-0000-000000000001', 'a0000000-0000-0000-0000-00000000000a', 't1',
          '10000000-0000-0000-0000-000000000001', 'a1000000-0000-0000-0000-000000000001', 'x');

INSERT INTO public.triggers (workflow_id, trigger_node_id, trigger_service, tool_id)
  VALUES ('a0000000-0000-0000-0000-00000000000a', 'a1000000-0000-0000-0000-000000000001', 'gmail', 'd0000000-0000-0000-0000-000000000001');
INSERT INTO public.user_nango_connections (user_id, source_tool, integration_id, provider_config_key, connection_id)
  VALUES ('f0000000-0000-0000-0000-000000000001', 'nango_gmail_toolkit', 'g', 'g', 'c');
INSERT INTO public.user_oauth_tokens (user_id, source_tool, token_data)
  VALUES ('f0000000-0000-0000-0000-000000000001', 'x', 'y');
