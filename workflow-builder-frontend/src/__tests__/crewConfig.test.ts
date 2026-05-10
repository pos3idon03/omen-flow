import { describe, it, expect } from 'vitest';
import { getDefaultConfig } from '../utils/nodeDefaults';
import type { AgentConfig, CrewConfig, CrewMember, ExecutionMode } from '../types/node';

describe('ExecutionMode type includes crew', () => {
  it('accepts crew as a valid execution mode', () => {
    const mode: ExecutionMode = 'crew';
    expect(mode).toBe('crew');
  });

  it('accepts all three modes', () => {
    const modes: ExecutionMode[] = ['solo', 'plan_execute', 'crew'];
    expect(modes).toHaveLength(3);
  });
});

describe('CrewMember interface', () => {
  it('accepts a valid crew member', () => {
    const member: CrewMember = { name: 'Researcher', role: 'Finds data', tools: ['tool1'] };
    expect(member.name).toBe('Researcher');
    expect(member.role).toBe('Finds data');
    expect(member.tools).toEqual(['tool1']);
  });

  it('accepts empty tools array', () => {
    const member: CrewMember = { name: 'Writer', role: 'Writes reports', tools: [] };
    expect(member.tools).toEqual([]);
  });
});

describe('CrewConfig interface', () => {
  it('accepts a valid crew config', () => {
    const cfg: CrewConfig = {
      members: [
        { name: 'Researcher', role: 'Research', tools: [] },
        { name: 'Writer', role: 'Write', tools: ['tool_a'] },
      ],
      delegation: 'deny',
      max_rounds: 5,
    };
    expect(cfg.members).toHaveLength(2);
    expect(cfg.delegation).toBe('deny');
    expect(cfg.max_rounds).toBe(5);
  });

  it('accepts allow delegation', () => {
    const cfg: CrewConfig = { members: [], delegation: 'allow', max_rounds: 3 };
    expect(cfg.delegation).toBe('allow');
  });
});

describe('AgentConfig includes crew_config', () => {
  it('accepts crew_config as optional field', () => {
    const agentCfg: AgentConfig = {
      execution_mode: 'crew',
      crew_config: {
        members: [{ name: 'Analyst', role: 'Analyze', tools: [] }],
        delegation: 'deny',
        max_rounds: 5,
      },
    };
    expect(agentCfg.crew_config).toBeDefined();
    expect(agentCfg.crew_config!.members).toHaveLength(1);
  });

  it('allows crew_config to be undefined', () => {
    const agentCfg: AgentConfig = { execution_mode: 'solo' };
    expect(agentCfg.crew_config).toBeUndefined();
  });
});

describe('getDefaultConfig does not include crew_config by default', () => {
  it('agent default config has solo execution mode', () => {
    const config = getDefaultConfig('agent');
    expect(config.execution_mode).toBe('solo');
  });

  it('agent default config does not have crew_config', () => {
    const config = getDefaultConfig('agent');
    expect(config).not.toHaveProperty('crew_config');
  });

  it('agent default config has expected fields', () => {
    const config = getDefaultConfig('agent');
    expect(config).toHaveProperty('llm_config');
    expect(config).toHaveProperty('prompt');
    expect(config).toHaveProperty('skills');
    expect(config).toHaveProperty('output_format');
    expect(config).toHaveProperty('capability');
    expect(config).toHaveProperty('execution_mode');
  });
});
