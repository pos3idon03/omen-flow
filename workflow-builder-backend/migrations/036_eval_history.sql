-- Add columns for evaluation run history, baselines, and regression alerts.

ALTER TABLE rag_evaluation_results
    ADD COLUMN IF NOT EXISTS run_label TEXT,
    ADD COLUMN IF NOT EXISTS config_snapshot JSONB DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS is_baseline BOOLEAN DEFAULT false,
    ADD COLUMN IF NOT EXISTS regression_alerts JSONB DEFAULT '[]';

CREATE INDEX IF NOT EXISTS idx_eval_results_store_baseline
    ON rag_evaluation_results(rag_store_id, is_baseline);
