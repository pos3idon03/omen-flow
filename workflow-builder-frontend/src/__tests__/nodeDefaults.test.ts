import { describe, it, expect } from 'vitest';
import {
  getDefaultConfig,
  getSupervisorDefaultPrompt,
  AGENT_DEFAULT_PROMPT,
  SUPERVISOR_DEFAULT_PROMPT,
  CLARIFIER_DEFAULT_PROMPT,
  APPROVER_DEFAULT_PROMPT,
} from '../utils/nodeDefaults';
import { NODE_TYPE_LABELS } from '../types/node';
import type { NodeResponse, NodeType } from '../types/node';
import type { PromptConfig } from '../types/node';

const PROMPT_KEYS: (keyof PromptConfig)[] = ['role', 'task', 'constraints', 'structure', 'examples'];

describe('AGENT_DEFAULT_PROMPT', () => {
  it('has all prompt fields', () => {
    for (const key of PROMPT_KEYS) {
      expect(AGENT_DEFAULT_PROMPT).toHaveProperty(key);
    }
  });

  it('has empty role for user to fill in', () => {
    expect(AGENT_DEFAULT_PROMPT.role).toBe('');
  });

  it('has pre-filled execution protocol in task field', () => {
    expect(AGENT_DEFAULT_PROMPT.task).toContain('Tool Alignment');
    expect(AGENT_DEFAULT_PROMPT.task).toContain('Strict Execution');
    expect(AGENT_DEFAULT_PROMPT.task).toContain('Response States');
  });

  it('has pre-filled constraints', () => {
    expect(AGENT_DEFAULT_PROMPT.constraints).toContain('Anti-Hallucination');
    expect(AGENT_DEFAULT_PROMPT.constraints).toContain('Reporting');
  });

  it('has pre-filled output structure', () => {
    expect(AGENT_DEFAULT_PROMPT.structure).toContain('technical summary');
  });
});

describe('SUPERVISOR_DEFAULT_PROMPT', () => {
  it('has all prompt fields', () => {
    for (const key of PROMPT_KEYS) {
      expect(SUPERVISOR_DEFAULT_PROMPT).toHaveProperty(key);
    }
  });

  it('has pre-filled operating principles in task', () => {
    expect(SUPERVISOR_DEFAULT_PROMPT.task).toContain('Intent Analysis');
    expect(SUPERVISOR_DEFAULT_PROMPT.task).toContain('Dynamic Delegation');
    expect(SUPERVISOR_DEFAULT_PROMPT.task).toContain('Diagnostic Review');
  });

  it('has pre-filled constraints', () => {
    expect(SUPERVISOR_DEFAULT_PROMPT.constraints).toContain('Never guess');
  });

  it('has output structure aligned with SupervisorReasoning schema', () => {
    expect(SUPERVISOR_DEFAULT_PROMPT.structure).toContain('next_nodes');
    expect(SUPERVISOR_DEFAULT_PROMPT.structure).toContain('finish');
    expect(SUPERVISOR_DEFAULT_PROMPT.structure).toContain('agent_instructions');
    expect(SUPERVISOR_DEFAULT_PROMPT.structure).toContain('Operating Principles');
  });

  it('does not reference stale schema fields', () => {
    expect(SUPERVISOR_DEFAULT_PROMPT.structure).not.toContain('next_worker');
    expect(SUPERVISOR_DEFAULT_PROMPT.structure).not.toContain('handoff_instruction');
  });
});

describe('CLARIFIER_DEFAULT_PROMPT', () => {
  it('has all prompt fields', () => {
    for (const key of PROMPT_KEYS) {
      expect(CLARIFIER_DEFAULT_PROMPT).toHaveProperty(key);
    }
  });

  it('mentions Clarification Liaison in role', () => {
    expect(CLARIFIER_DEFAULT_PROMPT.role).toContain('Clarification Liaison');
  });

  it('has operating protocol steps', () => {
    expect(CLARIFIER_DEFAULT_PROMPT.task).toContain('Analyze the Gap');
    expect(CLARIFIER_DEFAULT_PROMPT.task).toContain('Human-Friendly Translation');
  });

  it('has no-action constraint', () => {
    expect(CLARIFIER_DEFAULT_PROMPT.constraints).toContain('No Action');
  });
});

describe('APPROVER_DEFAULT_PROMPT', () => {
  it('has all prompt fields', () => {
    for (const key of PROMPT_KEYS) {
      expect(APPROVER_DEFAULT_PROMPT).toHaveProperty(key);
    }
  });

  it('mentions Approval Reviewer in role', () => {
    expect(APPROVER_DEFAULT_PROMPT.role).toContain('Approval Reviewer');
  });

  it('has approval checkpoint step in task', () => {
    expect(APPROVER_DEFAULT_PROMPT.task).toContain('Present Content');
    expect(APPROVER_DEFAULT_PROMPT.task).toContain('Request Decision');
    expect(APPROVER_DEFAULT_PROMPT.task).toContain('Approval Checkpoint');
  });

  it('has mandatory-stop constraint', () => {
    expect(APPROVER_DEFAULT_PROMPT.constraints).toContain('Mandatory Stop');
  });
});

describe('getDefaultConfig', () => {
  it.each(Object.keys(NODE_TYPE_LABELS) as NodeType[])('chooses no model for a new %s', (type) => {
    expect(getDefaultConfig(type)).not.toHaveProperty('llm_config');
  });

  it('returns agent config with pre-filled prompt', () => {
    const config = getDefaultConfig('agent');
    const prompt = config.prompt as PromptConfig;
    expect(prompt.task).toContain('Tool Alignment');
    expect(prompt.constraints).toContain('Anti-Hallucination');
  });

  it('returns agent config with pdf_ocr_mode defaulting to paddleocr', () => {
    const config = getDefaultConfig('agent');
    expect(config.pdf_ocr_mode).toBe('paddleocr');
  });

  it('returns supervisor config with prompt', () => {
    const config = getDefaultConfig('supervisor');
    const prompt = config.prompt as PromptConfig;
    expect(prompt.task).toContain('Intent Analysis');
  });

  it('returns human config with clarifier prompt and input mode', () => {
    const config = getDefaultConfig('human');
    expect(config.requires_approval).toBeUndefined();
    expect(config.approval_mode).toBe('input');
    const prompt = config.prompt as PromptConfig;
    expect(prompt.role).toContain('Clarification Liaison');
  });

  it('human default approval_mode is input', () => {
    const config = getDefaultConfig('human');
    expect(config.approval_mode).toBe('input');
  });

  it('supervisor default config includes sequential: false (auto parallel)', () => {
    const config = getDefaultConfig('supervisor');
    expect(config.sequential).toBe(false);
  });

});

describe('getSupervisorDefaultPrompt', () => {
  const makeAgentNode = (name: string, description: string): NodeResponse => ({
    id: `id-${name}`,
    workflow_id: 'wf1',
    node_type: 'agent',
    name,
    description,
    config: {},
  });

  it('fills role with workflow name', () => {
    const result = getSupervisorDefaultPrompt('Sales Pipeline', []);
    expect(result.role).toContain('Sales Pipeline');
    expect(result.role).toContain('Orchestrator');
  });

  it('populates system topology in role with agent nodes', () => {
    const agents: NodeResponse[] = [
      makeAgentNode('Email Agent', 'Handles email tasks'),
      makeAgentNode('Search Agent', 'Searches the web'),
    ];
    const result = getSupervisorDefaultPrompt('My Workflow', agents);
    expect(result.role).toContain('Email Agent');
    expect(result.role).toContain('Handles email tasks');
    expect(result.role).toContain('Search Agent');
  });

  it('filters out non-agent nodes', () => {
    const nodes: NodeResponse[] = [
      makeAgentNode('Agent A', 'Does A'),
      { id: 'sup1', workflow_id: 'wf1', node_type: 'supervisor', name: 'Supervisor', description: 'Orchestrates', config: {} },
      { id: 'h1', workflow_id: 'wf1', node_type: 'human', name: 'Clarifier', description: 'Asks questions', config: {} },
    ];
    const result = getSupervisorDefaultPrompt('Test', nodes);
    expect(result.role).toContain('Agent A');
    expect(result.role).not.toContain('Supervisor');
    expect(result.role).not.toContain('Clarifier');
  });

  it('returns placeholder when no agents exist', () => {
    const result = getSupervisorDefaultPrompt('Empty WF', []);
    expect(result.role).toContain('Insert JSON Registry');
  });

  it('preserves operating principles from base constant', () => {
    const result = getSupervisorDefaultPrompt('WF', []);
    expect(result.task).toBe(SUPERVISOR_DEFAULT_PROMPT.task);
    expect(result.constraints).toBe(SUPERVISOR_DEFAULT_PROMPT.constraints);
    expect(result.structure).toBe(SUPERVISOR_DEFAULT_PROMPT.structure);
  });
});

describe('getSupervisorDefaultPrompt – topology refresh for edit mode', () => {
  const makeAgentNode = (name: string, description: string): NodeResponse => ({
    id: `id-${name}`,
    workflow_id: 'wf1',
    node_type: 'agent',
    name,
    description,
    config: {},
  });

  it('produces fresh topology that differs from stale saved role', () => {
    const currentNodes: NodeResponse[] = [
      makeAgentNode('NewAgent', 'Just added'),
    ];
    const fresh = getSupervisorDefaultPrompt('WF', currentNodes);
    expect(fresh.role).toContain('NewAgent');
    expect(fresh.role).toContain('Just added');
    expect(fresh.role).not.toContain('OldAgent');
  });

  it('fresh prompt preserves operating principles from base', () => {
    const currentNodes: NodeResponse[] = [
      makeAgentNode('AgentX', 'Does X'),
      makeAgentNode('AgentY', 'Does Y'),
    ];
    const fresh = getSupervisorDefaultPrompt('Acme', currentNodes);

    expect(fresh.role).toContain('Acme');
    expect(fresh.role).toContain('AgentX');
    expect(fresh.role).toContain('AgentY');
    expect(fresh.task).toBe(SUPERVISOR_DEFAULT_PROMPT.task);
    expect(fresh.constraints).toBe(SUPERVISOR_DEFAULT_PROMPT.constraints);
    expect(fresh.structure).toBe(SUPERVISOR_DEFAULT_PROMPT.structure);
  });
});
