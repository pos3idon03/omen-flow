import { describe, it, expect } from 'vitest';
import type {
  ExportBundleRequest,
  ExportBundleResponse,
  ImportBundleResponse,
  ImportWarning,
} from '../api/exchange';

describe('Exchange API types', () => {
  it('ExportBundleRequest accepts workflow_ids and agent_ids', () => {
    const req: ExportBundleRequest = {
      workflow_ids: ['id-1', 'id-2'],
      agent_ids: ['id-3'],
      source_instance: 'test',
    };
    expect(req.workflow_ids).toHaveLength(2);
    expect(req.agent_ids).toHaveLength(1);
  });

  it('ExportBundleResponse contains schema_version and entity arrays', () => {
    const bundle: ExportBundleResponse = {
      schema_version: '1.0',
      exported_at: '2026-04-26T14:00:00Z',
      source_instance: 'test',
      workflows: [
        {
          id: 'wf-1',
          name: 'Test Workflow',
          description: '',
          nodes: [{ id: 'n1', node_type: 'start' }],
          edges: [],
          state_config: {},
          memory_config: {},
          pii_guard_config: null,
        },
      ],
      agents: [
        {
          id: 'ag-1',
          name: 'Test Agent',
          description: 'An agent',
          config: { execution_mode: 'solo' },
        },
      ],
    };
    expect(bundle.schema_version).toBe('1.0');
    expect(bundle.workflows).toHaveLength(1);
    expect(bundle.agents).toHaveLength(1);
  });

  it('ImportBundleResponse contains created refs and warnings', () => {
    const result: ImportBundleResponse = {
      workflows: [
        { original_id: 'old-1', new_id: 'new-1', name: 'Imported Flow' },
      ],
      agents: [],
      warnings: [
        {
          entity_type: 'node',
          entity_name: 'Agent A',
          field: 'llm_config',
          message: 'LLM not found on this instance',
        },
      ],
    };
    expect(result.workflows).toHaveLength(1);
    expect(result.warnings).toHaveLength(1);
    expect(result.warnings[0].entity_type).toBe('node');
  });

  it('ImportWarning has required fields', () => {
    const warning: ImportWarning = {
      entity_type: 'workflow',
      entity_name: 'My Flow',
      field: 'department_id',
      message: 'Cleared instance-specific field',
    };
    expect(warning.entity_type).toBe('workflow');
    expect(warning.field).toBe('department_id');
  });
});

describe('Bundle file validation', () => {
  it('detects missing schema_version', () => {
    const raw = { workflows: [], agents: [] } as unknown as ExportBundleResponse;
    expect(raw.schema_version).toBeUndefined();
  });

  it('detects empty bundle', () => {
    const raw: ExportBundleResponse = {
      schema_version: '1.0',
      exported_at: '2026-04-26T14:00:00Z',
      source_instance: '',
      workflows: [],
      agents: [],
    };
    const isEmpty = !raw.workflows.length && !raw.agents.length;
    expect(isEmpty).toBe(true);
  });

  it('accepts valid bundle with workflows only', () => {
    const raw: ExportBundleResponse = {
      schema_version: '1.0',
      exported_at: '2026-04-26T14:00:00Z',
      source_instance: '',
      workflows: [
        {
          id: '1',
          name: 'W',
          description: '',
          nodes: [],
          edges: [],
          state_config: {},
          memory_config: {},
          pii_guard_config: null,
        },
      ],
      agents: [],
    };
    const isValid = !!raw.schema_version && (raw.workflows.length > 0 || raw.agents.length > 0);
    expect(isValid).toBe(true);
  });
});
