-- Agent Trust & Reasoning Panel: evaluations table
-- Stores LLM-as-Judge evaluation results for workflow executions.

CREATE TABLE IF NOT EXISTS evaluations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  thread_id TEXT NOT NULL,
  workflow_id TEXT NOT NULL,
  trace_id TEXT,
  overall_score NUMERIC(3,2),
  dimensions JSONB DEFAULT '[]',
  path_taken JSONB DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TIMESTAMPTZ DEFAULT now(),
  completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_evaluations_thread_id ON evaluations(thread_id);
CREATE INDEX IF NOT EXISTS idx_evaluations_status ON evaluations(status);
