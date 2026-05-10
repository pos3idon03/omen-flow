-- Add PostgreSQL full-text search capability to rag_embeddings for
-- BM25-style keyword retrieval alongside vector similarity search.

-- 1. Add tsvector column
ALTER TABLE rag_embeddings ADD COLUMN IF NOT EXISTS chunk_tsv tsvector;

-- 2. Populate from existing rows
UPDATE rag_embeddings
SET chunk_tsv = to_tsvector('english', coalesce(chunk_text, ''))
WHERE chunk_tsv IS NULL;

-- 3. GIN index for fast full-text queries
CREATE INDEX IF NOT EXISTS rag_embeddings_tsv_idx
    ON rag_embeddings USING gin (chunk_tsv);

-- 4. Auto-populate trigger on insert/update
CREATE OR REPLACE FUNCTION rag_embeddings_tsv_trigger() RETURNS trigger AS $$
BEGIN
    NEW.chunk_tsv := to_tsvector('english', coalesce(NEW.chunk_text, ''));
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_rag_embeddings_tsv ON rag_embeddings;
CREATE TRIGGER trg_rag_embeddings_tsv
    BEFORE INSERT OR UPDATE OF chunk_text ON rag_embeddings
    FOR EACH ROW
    EXECUTE FUNCTION rag_embeddings_tsv_trigger();

-- 5. RPC function for keyword search with ts_rank scoring
CREATE OR REPLACE FUNCTION keyword_search_rag_embeddings(
    query_text TEXT,
    match_count INT DEFAULT 10,
    filter_store_id UUID DEFAULT NULL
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
        AND e.chunk_tsv @@ plainto_tsquery('english', query_text)
    ORDER BY rank DESC
    LIMIT match_count;
END;
$$;
