-- Golden test scenarios for workflow accuracy evaluation
CREATE TABLE IF NOT EXISTS workflow_golden_scenarios (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id     UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    input_message   TEXT NOT NULL,
    expected_output TEXT NOT NULL,
    tags            JSONB NOT NULL DEFAULT '[]',
    status          TEXT NOT NULL DEFAULT 'approved',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_golden_scenarios_workflow
    ON workflow_golden_scenarios (workflow_id);

-- Accuracy evaluation run results
CREATE TABLE IF NOT EXISTS workflow_accuracy_runs (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id      UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    status           TEXT NOT NULL DEFAULT 'pending',
    total_scenarios  INT NOT NULL DEFAULT 0,
    passed           INT NOT NULL DEFAULT 0,
    failed           INT NOT NULL DEFAULT 0,
    overall_score    NUMERIC(5, 2),
    results          JSONB NOT NULL DEFAULT '[]',
    summary          JSONB NOT NULL DEFAULT '{}',
    run_label        TEXT,
    is_baseline      BOOLEAN NOT NULL DEFAULT FALSE,
    started_at       TIMESTAMPTZ,
    completed_at     TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_accuracy_runs_workflow
    ON workflow_accuracy_runs (workflow_id);
