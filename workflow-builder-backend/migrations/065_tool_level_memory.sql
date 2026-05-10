-- Add tool-level memory scoping: memories can now be linked to a specific
-- tool so that learnings about a tool travel across all workflows using it.

-- Optional FK to the tools table; SET NULL on tool deletion preserves the
-- memory content even if the tool is removed.
ALTER TABLE workflow_memories
    ADD COLUMN IF NOT EXISTS tool_id UUID REFERENCES tools(id) ON DELETE SET NULL;

-- Allow 'tool' as a valid scope alongside 'workflow' and 'org'.
ALTER TABLE workflow_memories
    DROP CONSTRAINT IF EXISTS workflow_memories_scope_check;
ALTER TABLE workflow_memories
    ADD CONSTRAINT workflow_memories_scope_check
    CHECK (scope IN ('workflow', 'org', 'tool'));

-- Make workflow_id nullable so tool-scoped memories that are not tied to
-- any single workflow can exist.
ALTER TABLE workflow_memories
    ALTER COLUMN workflow_id DROP NOT NULL;

-- Drop the existing FK constraint that requires workflow_id, then re-add
-- it as nullable-friendly (the column already references workflows).
ALTER TABLE workflow_memories
    DROP CONSTRAINT IF EXISTS workflow_memories_workflow_id_fkey;
ALTER TABLE workflow_memories
    ADD CONSTRAINT workflow_memories_workflow_id_fkey
    FOREIGN KEY (workflow_id) REFERENCES workflows(id) ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS workflow_memories_tool_idx
    ON workflow_memories(tool_id) WHERE tool_id IS NOT NULL;

-- RPC: cosine similarity search scoped to a set of tool IDs.
CREATE OR REPLACE FUNCTION match_tool_memories(
    query_embedding VECTOR,
    match_count INT DEFAULT 5,
    filter_tool_ids UUID[] DEFAULT '{}'
)
RETURNS TABLE (
    id UUID,
    org_id TEXT,
    workflow_id UUID,
    tool_id UUID,
    memory_type TEXT,
    scope TEXT,
    content TEXT,
    source_thread_id TEXT,
    access_count INT,
    pinned BOOLEAN,
    similarity FLOAT
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT
        m.id,
        m.org_id,
        m.workflow_id,
        m.tool_id,
        m.memory_type,
        m.scope,
        m.content,
        m.source_thread_id,
        m.access_count,
        m.pinned,
        (1 - (m.embedding <=> query_embedding))::FLOAT AS similarity
    FROM workflow_memories m
    WHERE
        m.embedding IS NOT NULL
        AND m.tool_id IS NOT NULL
        AND m.tool_id = ANY(filter_tool_ids)
    ORDER BY m.embedding <=> query_embedding
    LIMIT match_count;
END;
$$;

-- The original match_workflow_memories returns fewer columns than the new
-- version (missing tool_id, pinned).  PostgreSQL cannot alter the return
-- type of an existing function via CREATE OR REPLACE, so drop it first.
DROP FUNCTION IF EXISTS match_workflow_memories(VECTOR, INT, UUID, TEXT);

CREATE OR REPLACE FUNCTION match_workflow_memories(
    query_embedding VECTOR,
    match_count INT DEFAULT 5,
    filter_workflow_id UUID DEFAULT NULL,
    filter_org_id TEXT DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    org_id TEXT,
    workflow_id UUID,
    tool_id UUID,
    memory_type TEXT,
    scope TEXT,
    content TEXT,
    source_thread_id TEXT,
    access_count INT,
    pinned BOOLEAN,
    similarity FLOAT
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT
        m.id,
        m.org_id,
        m.workflow_id,
        m.tool_id,
        m.memory_type,
        m.scope,
        m.content,
        m.source_thread_id,
        m.access_count,
        m.pinned,
        (1 - (m.embedding <=> query_embedding))::FLOAT AS similarity
    FROM workflow_memories m
    WHERE
        m.embedding IS NOT NULL
        AND m.scope != 'tool'
        AND (
            (filter_workflow_id IS NOT NULL AND m.workflow_id = filter_workflow_id)
            OR (filter_org_id IS NOT NULL AND m.scope = 'org' AND m.org_id = filter_org_id)
        )
    ORDER BY m.embedding <=> query_embedding
    LIMIT match_count;
END;
$$;
