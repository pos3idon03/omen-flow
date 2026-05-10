-- Add attachment support to golden scenarios
ALTER TABLE workflow_golden_scenarios
  ADD COLUMN IF NOT EXISTS input_attachments JSONB NOT NULL DEFAULT '[]',
  ADD COLUMN IF NOT EXISTS expected_output_attachments JSONB NOT NULL DEFAULT '[]';
