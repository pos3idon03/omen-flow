-- Rows for 085, applied before it. The name says what deep_agents must be after it.
\set ON_ERROR_STOP 1
INSERT INTO public.tools (id, name, source_tool, url, tool_type) VALUES
  (gen_random_uuid(), 'on: empty address',            'searxng_search',       '',   'langchain'),
  (gen_random_uuid(), 'on: no address',               'web_reader_toolkit',   NULL, 'library'),
  (gen_random_uuid(), 'on: spaces as address',        'searxng_news_search',  ' ',  'langchain'),
  (gen_random_uuid(), 'on: switched off later',       'searxng_image_search', '',   'langchain'),
  (gen_random_uuid(), 'off: server',                  NULL,             'https://other.example/mcp', 'mcp'),
  (gen_random_uuid(), 'off: server, built-in source', 'searxng_search', 'https://other.example/mcp', 'mcp'),
  (gen_random_uuid(), 'off: empty source',            '',               '',   'mcp'),
  (gen_random_uuid(), 'off: neither',                 NULL,             NULL, 'mcp');
