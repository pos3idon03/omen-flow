CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS rag_embeddings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rag_store_id UUID REFERENCES rag_stores(id) ON DELETE CASCADE,
    document_id UUID REFERENCES rag_documents(id) ON DELETE CASCADE,
    chunk_text TEXT NOT NULL,
    chunk_index INT,
    embedding vector(1536),
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS rag_embeddings_cosine_idx
    ON rag_embeddings USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);

ALTER TABLE rag_embeddings ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Allow all access to rag_embeddings" ON rag_embeddings
    FOR ALL USING (true) WITH CHECK (true);

GRANT ALL ON rag_embeddings TO anon, authenticated, service_role;
