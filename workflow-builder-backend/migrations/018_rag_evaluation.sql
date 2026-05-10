CREATE TABLE IF NOT EXISTS rag_ground_truth_questions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rag_store_id UUID REFERENCES rag_stores(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    expected_answer TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS rag_evaluation_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rag_store_id UUID REFERENCES rag_stores(id) ON DELETE CASCADE,
    results JSONB NOT NULL DEFAULT '[]',
    summary JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT now()
);

ALTER TABLE rag_ground_truth_questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE rag_evaluation_results ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Allow all access to rag_ground_truth_questions" ON rag_ground_truth_questions
    FOR ALL USING (true) WITH CHECK (true);

CREATE POLICY "Allow all access to rag_evaluation_results" ON rag_evaluation_results
    FOR ALL USING (true) WITH CHECK (true);

GRANT ALL ON rag_ground_truth_questions TO anon, authenticated, service_role;
GRANT ALL ON rag_evaluation_results TO anon, authenticated, service_role;
