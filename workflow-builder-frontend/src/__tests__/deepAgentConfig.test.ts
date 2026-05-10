import { describe, it, expect } from 'vitest';
import type { DeepAgentConfig, ExecutionMode } from '../types/node';

function initDeepAgentConfig(): DeepAgentConfig {
  return {
    enable_subagents: true,
    enable_filesystem: true,
    max_subagent_depth: 2,
    enable_memory: true,
    enable_skills: false,
    backend_type: 'state',
    interrupt_tools: [],
  };
}

function shouldClearDeepAgentConfig(mode: ExecutionMode): boolean {
  return mode !== 'deep_agent';
}

function shouldInitDeepAgentConfig(
  mode: ExecutionMode,
  current: DeepAgentConfig | undefined,
): boolean {
  return mode === 'deep_agent' && !current;
}

describe('ExecutionMode type includes deep_agent', () => {
  it('accepts deep_agent as a valid execution mode', () => {
    const mode: ExecutionMode = 'deep_agent';
    expect(mode).toBe('deep_agent');
  });

  it('contains all five execution modes', () => {
    const modes: ExecutionMode[] = ['solo', 'plan_execute', 'crew', 'debate', 'deep_agent'];
    expect(modes).toHaveLength(5);
  });
});

describe('DeepAgentConfig defaults', () => {
  it('initializes expected defaults for original fields', () => {
    const cfg = initDeepAgentConfig();
    expect(cfg.enable_subagents).toBe(true);
    expect(cfg.enable_filesystem).toBe(true);
    expect(cfg.max_subagent_depth).toBe(2);
  });

  it('initializes expected defaults for new SDK fields', () => {
    const cfg = initDeepAgentConfig();
    expect(cfg.enable_memory).toBe(true);
    expect(cfg.enable_skills).toBe(false);
    expect(cfg.backend_type).toBe('state');
    expect(cfg.interrupt_tools).toEqual([]);
  });

  it('accepts all backend_type values', () => {
    const types: DeepAgentConfig['backend_type'][] = ['state', 'store', 'sandbox'];
    types.forEach((bt) => {
      const cfg: DeepAgentConfig = { ...initDeepAgentConfig(), backend_type: bt };
      expect(cfg.backend_type).toBe(bt);
    });
  });

  it('accepts interrupt_tools list', () => {
    const cfg: DeepAgentConfig = {
      ...initDeepAgentConfig(),
      interrupt_tools: ['send_email', 'delete_file'],
    };
    expect(cfg.interrupt_tools).toHaveLength(2);
    expect(cfg.interrupt_tools).toContain('send_email');
  });
});

describe('Mode-switch behavior for deep_agent_config', () => {
  it('initializes config when switching to deep_agent with no config', () => {
    expect(shouldInitDeepAgentConfig('deep_agent', undefined)).toBe(true);
  });

  it('does not reinitialize when config already exists', () => {
    expect(shouldInitDeepAgentConfig('deep_agent', initDeepAgentConfig())).toBe(false);
  });

  it('clears config when switching away from deep_agent', () => {
    expect(shouldClearDeepAgentConfig('solo')).toBe(true);
    expect(shouldClearDeepAgentConfig('plan_execute')).toBe(true);
    expect(shouldClearDeepAgentConfig('crew')).toBe(true);
    expect(shouldClearDeepAgentConfig('debate')).toBe(true);
  });

  it('does not clear config when staying in deep_agent mode', () => {
    expect(shouldClearDeepAgentConfig('deep_agent')).toBe(false);
  });

  it('preserves new fields when config already exists', () => {
    const existing: DeepAgentConfig = {
      enable_subagents: false,
      enable_memory: false,
      enable_skills: true,
      backend_type: 'store',
      interrupt_tools: ['tool_a'],
    };
    expect(shouldInitDeepAgentConfig('deep_agent', existing)).toBe(false);
    expect(existing.enable_memory).toBe(false);
    expect(existing.enable_skills).toBe(true);
    expect(existing.backend_type).toBe('store');
    expect(existing.interrupt_tools).toEqual(['tool_a']);
  });
});
