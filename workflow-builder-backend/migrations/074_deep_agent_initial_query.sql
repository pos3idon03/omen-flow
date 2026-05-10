-- Add initial_query column to deep_agent_conversations for fast thread listing
ALTER TABLE deep_agent_conversations
  ADD COLUMN IF NOT EXISTS initial_query TEXT;

-- Backfill: extract first user message content (truncated to 120 chars) for existing rows
UPDATE deep_agent_conversations AS dc
SET initial_query = sub.content
FROM (
  SELECT DISTINCT ON (m.conversation_id)
    m.conversation_id,
    LEFT(m.content, 120) AS content
  FROM deep_agent_messages m
  WHERE m.role = 'user'
  ORDER BY m.conversation_id, m.created_at ASC
) AS sub
WHERE dc.id = sub.conversation_id
  AND dc.initial_query IS NULL;

-- Create the RPC function for unified threads listing with JOINs
CREATE OR REPLACE FUNCTION list_unified_threads(
  p_user_id UUID,
  p_limit INT DEFAULT 20,
  p_offset INT DEFAULT 0,
  p_conversation_type TEXT DEFAULT NULL,
  p_search TEXT DEFAULT NULL,
  p_date_from TIMESTAMPTZ DEFAULT NULL,
  p_date_to TIMESTAMPTZ DEFAULT NULL
)
RETURNS TABLE (
  id UUID,
  job_role_name TEXT,
  conversation_type TEXT,
  title TEXT,
  query TEXT,
  created_at TIMESTAMPTZ,
  kind TEXT,
  entity_name TEXT,
  total_count BIGINT
)
LANGUAGE plpgsql
STABLE
AS $$
BEGIN
  RETURN QUERY
  WITH unified AS (
    SELECT
      cc.id,
      jp.name AS job_role_name,
      COALESCE(cc.conversation_type, 'workflow') AS conversation_type,
      COALESCE(cc.title, 'Not Defined') AS title,
      cc.initial_query AS query,
      cc.created_at,
      'chat'::TEXT AS kind,
      CASE
        WHEN cc.conversation_type = 'free_planning' THEN 'Free Planning'
        WHEN cc.conversation_type = 'agent' AND cc.agent_id IS NOT NULL THEN a.name
        WHEN cc.workflow_id IS NOT NULL THEN w.name
        ELSE NULL
      END AS entity_name
    FROM chat_conversations cc
    LEFT JOIN job_positions jp ON jp.id = cc.job_position_id
    LEFT JOIN standalone_agents a ON cc.agent_id IS NOT NULL
                                     AND cc.agent_id ~ '^[0-9a-f]{8}-' 
                                     AND a.id = cc.agent_id::uuid
    LEFT JOIN workflows w ON cc.workflow_id IS NOT NULL
                             AND cc.workflow_id ~ '^[0-9a-f]{8}-'
                             AND w.id = cc.workflow_id::uuid
    WHERE cc.user_id = p_user_id::text

    UNION ALL

    SELECT
      dc.id,
      'Deep Agent'::TEXT AS job_role_name,
      'deep_agent'::TEXT AS conversation_type,
      COALESCE(dc.title, 'Not Defined') AS title,
      dc.initial_query AS query,
      COALESCE(dc.created_at, dc.updated_at) AS created_at,
      'deep_agent'::TEXT AS kind,
      'Deep Agent'::TEXT AS entity_name
    FROM deep_agent_conversations dc
    WHERE dc.user_id = p_user_id::text
  ),
  filtered AS (
    SELECT u.*
    FROM unified u
    WHERE (p_conversation_type IS NULL OR u.conversation_type = p_conversation_type)
      AND (p_search IS NULL OR (
        u.title ILIKE '%' || p_search || '%'
        OR u.query ILIKE '%' || p_search || '%'
        OR u.entity_name ILIKE '%' || p_search || '%'
        OR u.job_role_name ILIKE '%' || p_search || '%'
      ))
      AND (p_date_from IS NULL OR u.created_at >= p_date_from)
      AND (p_date_to IS NULL OR u.created_at <= p_date_to)
  )
  SELECT
    f.id,
    f.job_role_name,
    f.conversation_type,
    f.title,
    f.query,
    f.created_at,
    f.kind,
    f.entity_name,
    COUNT(*) OVER () AS total_count
  FROM filtered f
  ORDER BY f.created_at DESC
  LIMIT p_limit
  OFFSET p_offset;
END;
$$;
