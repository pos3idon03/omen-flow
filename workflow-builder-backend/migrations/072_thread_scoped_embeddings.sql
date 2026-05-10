-- Add thread_id to rag_embeddings so vectors can be scoped per conversation.
-- This allows document ingestion to persist across a thread instead of
-- being cleaned up after each workflow run.

ALTER TABLE rag_embeddings ADD COLUMN IF NOT EXISTS thread_id TEXT;

CREATE INDEX IF NOT EXISTS rag_embeddings_thread_id_idx
    ON rag_embeddings (thread_id)
    WHERE thread_id IS NOT NULL;

-- Recreate match_rag_embeddings with optional thread_id filtering.
-- The previous version (if any) only filtered by store_id.
CREATE OR REPLACE FUNCTION match_rag_embeddings(
    query_embedding vector,
    match_count INT DEFAULT 5,
    filter_store_id UUID DEFAULT NULL,
    filter_thread_id TEXT DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    chunk_text TEXT,
    chunk_index INT,
    metadata JSONB,
    document_id UUID,
    similarity FLOAT
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT
        e.id,
        e.chunk_text,
        e.chunk_index,
        e.metadata,
        e.document_id,
        (1 - (e.embedding <=> query_embedding))::FLOAT AS similarity
    FROM rag_embeddings e
    WHERE
        (filter_store_id IS NULL OR e.rag_store_id = filter_store_id)
        AND (filter_thread_id IS NULL OR e.thread_id = filter_thread_id)
    ORDER BY e.embedding <=> query_embedding
    LIMIT match_count;
END;
$$;

-- Also update keyword search RPC to support thread_id filtering.
CREATE OR REPLACE FUNCTION keyword_search_rag_embeddings(
    query_text TEXT,
    match_count INT DEFAULT 10,
    filter_store_id UUID DEFAULT NULL,
    filter_thread_id TEXT DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    chunk_text TEXT,
    chunk_index INT,
    metadata JSONB,
    rank FLOAT
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT
        e.id,
        e.chunk_text,
        e.chunk_index,
        e.metadata,
        ts_rank(e.chunk_tsv, plainto_tsquery('english', query_text))::FLOAT AS rank
    FROM rag_embeddings e
    WHERE
        (filter_store_id IS NULL OR e.rag_store_id = filter_store_id)
        AND (filter_thread_id IS NULL OR e.thread_id = filter_thread_id)
        AND e.chunk_tsv @@ plainto_tsquery('english', query_text)
    ORDER BY rank DESC
    LIMIT match_count;
END;
$$;
