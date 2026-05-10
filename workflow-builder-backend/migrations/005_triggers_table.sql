-- Trigger registration table: maps external event sources to workflows.
CREATE TABLE IF NOT EXISTS triggers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    trigger_node_id UUID NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    trigger_service TEXT NOT NULL,
    tool_id UUID REFERENCES tools(id),
    event_key TEXT,
    watch_resource TEXT,
    watch_expiration TIMESTAMPTZ,
    is_active BOOLEAN DEFAULT FALSE,
    config JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_triggers_workflow ON triggers(workflow_id);
CREATE INDEX IF NOT EXISTS idx_triggers_event_key ON triggers(trigger_service, event_key);
CREATE INDEX IF NOT EXISTS idx_triggers_active ON triggers(is_active) WHERE is_active = TRUE;
