import { describe, it, expect } from 'vitest';
import { getDefaultConfig, AGENT_DEFAULT_PROMPT } from '../utils/nodeDefaults';
import { NODE_TYPE_LABELS } from '../types/node';
import type { NodeType } from '../types/node';

describe('AGENT_DEFAULT_PROMPT', () => {
  it('leaves the role to the person and fills in the rest', () => {
    expect(AGENT_DEFAULT_PROMPT.role).toBe('');
    expect(AGENT_DEFAULT_PROMPT.task).toContain('Tool Alignment');
    expect(AGENT_DEFAULT_PROMPT.constraints).toContain('Anti-Hallucination');
    expect(AGENT_DEFAULT_PROMPT.structure).toContain('technical summary');
  });

  it('speaks of the steps around the agent, not of a supervisor', () => {
    const text = Object.values(AGENT_DEFAULT_PROMPT).join('\n');
    expect(text).toContain('the step before');
    expect(text).toContain('the next step');
    expect(text).not.toMatch(/supervisor|handoff/i);
  });
});

describe('getDefaultConfig', () => {
  it.each(Object.keys(NODE_TYPE_LABELS) as NodeType[])('chooses no model for a new %s', (type) => {
    expect(getDefaultConfig(type)).not.toHaveProperty('llm_config');
  });

  it('reads PDFs of a new agent with PaddleOCR', () => {
    expect(getDefaultConfig('agent').pdf_ocr_mode).toBe('paddleocr');
  });

  it('gives a new Code step, Decision and Approval what the server expects', () => {
    expect(getDefaultConfig('transformer')).toEqual({ transform_type: 'code' });
    expect(getDefaultConfig('router')).toEqual({ router_type: 'rule', conditions: [] });
    expect(getDefaultConfig('human')).toEqual({ approval_mode: 'input', notification_channel: 'approvals_page' });
  });
});
