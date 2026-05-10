CREATE TABLE workflow_schedules (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id uuid NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    enabled boolean NOT NULL DEFAULT true,
    interval_preset text NOT NULL,
    cron_expression text,
    start_at timestamptz NOT NULL,
    end_at timestamptz,
    next_run_at timestamptz NOT NULL,
    last_run_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    UNIQUE(workflow_id)
);
