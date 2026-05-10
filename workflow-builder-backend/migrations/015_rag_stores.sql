CREATE TABLE IF NOT EXISTS rag_stores (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    description TEXT DEFAULT '',
    status VARCHAR(50) DEFAULT 'draft',
    config JSONB DEFAULT '{}',
    neo4j_database VARCHAR(255),
    document_count INT DEFAULT 0,
    triple_count INT DEFAULT 0,
    error_message TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS rag_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rag_store_id UUID REFERENCES rag_stores(id) ON DELETE CASCADE,
    filename VARCHAR(500) NOT NULL,
    file_type VARCHAR(50),
    file_size BIGINT,
    storage_path VARCHAR(1000),
    status VARCHAR(50) DEFAULT 'uploaded',
    chunk_count INT DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now()
);

ALTER TABLE rag_stores ENABLE ROW LEVEL SECURITY;
ALTER TABLE rag_documents ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Allow all access to rag_stores" ON rag_stores
    FOR ALL USING (true) WITH CHECK (true);

CREATE POLICY "Allow all access to rag_documents" ON rag_documents
    FOR ALL USING (true) WITH CHECK (true);

GRANT ALL ON rag_stores TO anon, authenticated, service_role;
GRANT ALL ON rag_documents TO anon, authenticated, service_role;
