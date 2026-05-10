import { describe, it, expect } from 'vitest';
import type {
  ExecutionMode,
  CrewConfig,
  DebateConfig,
  DeepAgentConfig,
} from '../types/node';
import { isFieldVisible } from '../utils/executionModeFields';
import type { ConfigFieldKey } from '../utils/executionModeFields';

/**
 * Mirrors the merged-config logic from the execution mode onChange handler
 * in AgentConfigTabs.tsx so we can verify a single onConfigChange call
 * produces the correct result (no stale-closure overwrites).
 */
function buildExecutionModeChange(
  config: Record<string, unknown>,
  mode: ExecutionMode,
): Record<string, unknown> {
  const next: Record<string, unknown> = {
    ...config,
    execution_mode: mode,
    plan_config: mode === 'plan_execute' ? config.plan_config : undefined,
    crew_config: mode === 'crew' ? config.crew_config : undefined,
    debate_config: mode === 'debate' ? config.debate_config : undefined,
    deep_agent_config: mode === 'deep_agent' ? config.deep_agent_config : undefined,
  };
  if (mode === 'crew' && !(config.crew_config as CrewConfig | undefined)?.members?.length) {
    next.crew_config = { members: [], delegation: 'deny', max_rounds: 5 };
  }
  if (mode === 'debate' && !(config.debate_config as DebateConfig | undefined)?.perspectives?.length) {
    next.debate_config = { perspectives: [], max_rounds: 3, consensus_strategy: 'synthesis' };
  }
  if (mode === 'deep_agent' && !(config.deep_agent_config as DeepAgentConfig | undefined)) {
    next.deep_agent_config = { enable_subagents: true, enable_filesystem: true, max_subagent_depth: 2 };
  }
  return next;
}

const BASE_CONFIG: Record<string, unknown> = {
  llm_config: { llm: { vendor_name: 'gemini', name: 'gemini-2.5-flash' } },
  execution_mode: 'solo',
  skills: [],
  output_format: 'markdown',
};

describe('Execution mode change produces correct merged config', () => {
  it('switches from solo to plan_execute', () => {
    const result = buildExecutionModeChange(BASE_CONFIG, 'plan_execute');
    expect(result.execution_mode).toBe('plan_execute');
    expect(result.crew_config).toBeUndefined();
    expect(result.debate_config).toBeUndefined();
    expect(result.deep_agent_config).toBeUndefined();
    expect(result.llm_config).toEqual(BASE_CONFIG.llm_config);
  });

  it('switches from solo to crew and initializes default crew_config', () => {
    const result = buildExecutionModeChange(BASE_CONFIG, 'crew');
    expect(result.execution_mode).toBe('crew');
    expect(result.crew_config).toEqual({ members: [], delegation: 'deny', max_rounds: 5 });
    expect(result.plan_config).toBeUndefined();
    expect(result.debate_config).toBeUndefined();
    expect(result.deep_agent_config).toBeUndefined();
  });

  it('switches from solo to debate and initializes default debate_config', () => {
    const result = buildExecutionModeChange(BASE_CONFIG, 'debate');
    expect(result.execution_mode).toBe('debate');
    expect(result.debate_config).toEqual({
      perspectives: [],
      max_rounds: 3,
      consensus_strategy: 'synthesis',
    });
    expect(result.plan_config).toBeUndefined();
    expect(result.crew_config).toBeUndefined();
    expect(result.deep_agent_config).toBeUndefined();
  });

  it('switches from solo to deep_agent and initializes default deep_agent_config', () => {
    const result = buildExecutionModeChange(BASE_CONFIG, 'deep_agent');
    expect(result.execution_mode).toBe('deep_agent');
    expect(result.deep_agent_config).toEqual({
      enable_subagents: true,
      enable_filesystem: true,
      max_subagent_depth: 2,
    });
    expect(result.plan_config).toBeUndefined();
    expect(result.crew_config).toBeUndefined();
    expect(result.debate_config).toBeUndefined();
  });

  it('switches back to solo and clears all sub-configs', () => {
    const crewConfig: Record<string, unknown> = {
      ...BASE_CONFIG,
      execution_mode: 'crew',
      crew_config: { members: [{ name: 'A', role: 'R', tools: [] }], delegation: 'deny', max_rounds: 5 },
    };
    const result = buildExecutionModeChange(crewConfig, 'solo');
    expect(result.execution_mode).toBe('solo');
    expect(result.crew_config).toBeUndefined();
    expect(result.plan_config).toBeUndefined();
    expect(result.debate_config).toBeUndefined();
    expect(result.deep_agent_config).toBeUndefined();
  });

  it('preserves existing crew_config when switching from crew to crew (no-op)', () => {
    const existingCrew: CrewConfig = {
      members: [{ name: 'Dev', role: 'Code', tools: ['tool1'] }],
      delegation: 'allow',
      max_rounds: 10,
    };
    const config: Record<string, unknown> = {
      ...BASE_CONFIG,
      execution_mode: 'crew',
      crew_config: existingCrew,
    };
    const result = buildExecutionModeChange(config, 'crew');
    expect(result.execution_mode).toBe('crew');
    expect(result.crew_config).toEqual(existingCrew);
  });

  it('preserves unrelated config fields across mode switches', () => {
    const config: Record<string, unknown> = {
      ...BASE_CONFIG,
      prompt: { role: 'test', task: '', constraints: '', structure: '' },
      prompt_id: 'p1',
      max_tool_rounds: 20,
    };
    const result = buildExecutionModeChange(config, 'plan_execute');
    expect(result.execution_mode).toBe('plan_execute');
    expect(result.prompt).toEqual(config.prompt);
    expect(result.prompt_id).toBe('p1');
    expect(result.max_tool_rounds).toBe(20);
    expect(result.llm_config).toEqual(BASE_CONFIG.llm_config);
  });

  it('switches from crew to debate, clearing crew and initializing debate', () => {
    const config: Record<string, unknown> = {
      ...BASE_CONFIG,
      execution_mode: 'crew',
      crew_config: { members: [{ name: 'A', role: 'R', tools: [] }], delegation: 'deny', max_rounds: 5 },
    };
    const result = buildExecutionModeChange(config, 'debate');
    expect(result.execution_mode).toBe('debate');
    expect(result.crew_config).toBeUndefined();
    expect(result.debate_config).toEqual({
      perspectives: [],
      max_rounds: 3,
      consensus_strategy: 'synthesis',
    });
  });
});

describe('Prompt library selection produces correct merged config', () => {
  function buildPromptLibraryChange(
    config: Record<string, unknown>,
    selected: { id: string; role: string; task: string; constraints: string; structure: string } | null,
  ): Record<string, unknown> {
    if (!selected) {
      return { ...config, prompt_id: undefined };
    }
    return {
      ...config,
      prompt: {
        role: selected.role,
        task: selected.task,
        constraints: selected.constraints,
        structure: selected.structure,
      },
      prompt_id: selected.id,
    };
  }

  it('sets both prompt and prompt_id in a single merge', () => {
    const result = buildPromptLibraryChange(BASE_CONFIG, {
      id: 'p1',
      role: 'Helper',
      task: 'do things',
      constraints: 'none',
      structure: 'free',
    });
    expect(result.prompt_id).toBe('p1');
    expect(result.prompt).toEqual({
      role: 'Helper',
      task: 'do things',
      constraints: 'none',
      structure: 'free',
    });
    expect(result.llm_config).toEqual(BASE_CONFIG.llm_config);
  });

  it('clears prompt_id when deselecting', () => {
    const config = { ...BASE_CONFIG, prompt_id: 'old-id' };
    const result = buildPromptLibraryChange(config, null);
    expect(result.prompt_id).toBeUndefined();
    expect(result.llm_config).toEqual(BASE_CONFIG.llm_config);
  });
});

describe('Field visibility is consistent with mode change logic', () => {
  const TOOL_LOOP_FIELDS: ConfigFieldKey[] = [
    'max_tool_rounds',
    'tool_timeout',
    'max_tool_result_chars',
    'max_llm_retries',
    'parallel_tool_calls',
  ];

  it('solo mode exposes all tool-loop fields', () => {
    const result = buildExecutionModeChange(BASE_CONFIG, 'solo');
    expect(result.execution_mode).toBe('solo');
    for (const field of TOOL_LOOP_FIELDS) {
      expect(isFieldVisible('solo', field)).toBe(true);
    }
  });

  it('deep_agent mode hides tool-loop fields but keeps max_iterations', () => {
    const result = buildExecutionModeChange(BASE_CONFIG, 'deep_agent');
    expect(result.execution_mode).toBe('deep_agent');
    for (const field of TOOL_LOOP_FIELDS) {
      expect(isFieldVisible('deep_agent', field)).toBe(false);
    }
    expect(isFieldVisible('deep_agent', 'max_iterations')).toBe(true);
  });

  it('debate mode hides tool-loop fields and max_iterations', () => {
    const result = buildExecutionModeChange(BASE_CONFIG, 'debate');
    expect(result.execution_mode).toBe('debate');
    for (const field of TOOL_LOOP_FIELDS) {
      expect(isFieldVisible('debate', field)).toBe(false);
    }
    expect(isFieldVisible('debate', 'max_iterations')).toBe(false);
  });

  it('plan_execute and crew modes expose all fields', () => {
    for (const mode of ['plan_execute', 'crew'] as ExecutionMode[]) {
      for (const field of TOOL_LOOP_FIELDS) {
        expect(isFieldVisible(mode, field)).toBe(true);
      }
      expect(isFieldVisible(mode, 'max_iterations')).toBe(true);
    }
  });
});
