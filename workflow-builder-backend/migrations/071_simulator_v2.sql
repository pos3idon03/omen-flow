-- Simulator V2: Test Suites and Runs tables
-- Supports both workflow and standalone agent testing with trace-based evaluation

-- Test Suites
CREATE TABLE IF NOT EXISTS simulator_test_suites (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type TEXT NOT NULL CHECK (entity_type IN ('workflow', 'agent')),
    entity_id UUID NOT NULL,
    name TEXT NOT NULL DEFAULT 'Default Suite',
    description TEXT DEFAULT '',
    scenarios JSONB NOT NULL DEFAULT '[]'::jsonb,
    evaluators JSONB NOT NULL DEFAULT '[]'::jsonb,
    settings JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_simulator_suites_entity
    ON simulator_test_suites (entity_type, entity_id);

-- Simulator Runs
CREATE TABLE IF NOT EXISTS simulator_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    suite_id UUID REFERENCES simulator_test_suites(id) ON DELETE SET NULL,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('workflow', 'agent')),
    entity_id UUID NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    total_scenarios INTEGER NOT NULL DEFAULT 0,
    passed INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    overall_score NUMERIC(5, 2),
    health_score NUMERIC(5, 2),
    results JSONB NOT NULL DEFAULT '[]'::jsonb,
    trace_data JSONB NOT NULL DEFAULT '[]'::jsonb,
    eval_results JSONB NOT NULL DEFAULT '{}'::jsonb,
    static_analysis JSONB,
    summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    run_label TEXT,
    is_baseline BOOLEAN DEFAULT FALSE,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_simulator_runs_entity
    ON simulator_runs (entity_type, entity_id);

CREATE INDEX IF NOT EXISTS idx_simulator_runs_suite
    ON simulator_runs (suite_id);

CREATE INDEX IF NOT EXISTS idx_simulator_runs_status
    ON simulator_runs (status);

-- RLS Policies
ALTER TABLE simulator_test_suites ENABLE ROW LEVEL SECURITY;
ALTER TABLE simulator_runs ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Allow all access to simulator_test_suites"
    ON simulator_test_suites FOR ALL
    USING (true) WITH CHECK (true);

CREATE POLICY "Allow all access to simulator_runs"
    ON simulator_runs FOR ALL
    USING (true) WITH CHECK (true);
