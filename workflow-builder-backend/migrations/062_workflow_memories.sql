-- Cross-run memory for workflows: stores distilled lessons, tool patterns,
-- plan outcomes, and domain insights extracted after each workflow execution.
-- Memories are embedded as vectors for semantic retrieval at run start.

CREATE TABLE IF NOT EXISTS workflow_memories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id TEXT NOT NULL,
    workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    memory_type TEXT NOT NULL CHECK (memory_type IN (
        'lesson', 'tool_pattern', 'plan_outcome', 'domain_insight'
    )),
    scope TEXT NOT NULL DEFAULT 'workflow' CHECK (scope IN ('workflow', 'org')),
    content TEXT NOT NULL,
    embedding VECTOR,
    source_thread_id TEXT,
    access_count INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS workflow_memories_workflow_idx
    ON workflow_memories(workflow_id);
CREATE INDEX IF NOT EXISTS workflow_memories_org_scope_idx
    ON workflow_memories(org_id, scope);

ALTER TABLE workflow_memories ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Allow all access to workflow_memories" ON workflow_memories
    FOR ALL USING (true) WITH CHECK (true);

GRANT ALL ON workflow_memories TO anon, authenticated, service_role;

-- RPC for cosine similarity search against workflow memories.
-- Retrieves memories scoped to a specific workflow OR org-wide memories
-- visible to all workflows in the same org.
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
    memory_type TEXT,
    scope TEXT,
    content TEXT,
    source_thread_id TEXT,
    access_count INT,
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
        m.memory_type,
        m.scope,
        m.content,
        m.source_thread_id,
        m.access_count,
        (1 - (m.embedding <=> query_embedding))::FLOAT AS similarity
    FROM workflow_memories m
    WHERE
        m.embedding IS NOT NULL
        AND (
            (filter_workflow_id IS NOT NULL AND m.workflow_id = filter_workflow_id)
            OR (filter_org_id IS NOT NULL AND m.scope = 'org' AND m.org_id = filter_org_id)
        )
    ORDER BY m.embedding <=> query_embedding
    LIMIT match_count;
END;
$$;
