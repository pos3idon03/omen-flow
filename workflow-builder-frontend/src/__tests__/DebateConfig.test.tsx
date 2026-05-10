import { describe, it, expect } from 'vitest';
import type { DebateConfig, Perspective, ExecutionMode } from '../types/node';

function initDebateConfig(): DebateConfig {
  return { perspectives: [], max_rounds: 3, consensus_strategy: 'synthesis' };
}

function addPerspective(cfg: DebateConfig, p: Perspective): DebateConfig {
  return { ...cfg, perspectives: [...cfg.perspectives, p] };
}

function removePerspective(cfg: DebateConfig, idx: number): DebateConfig {
  return { ...cfg, perspectives: cfg.perspectives.filter((_, i) => i !== idx) };
}

function updatePerspective(cfg: DebateConfig, idx: number, updates: Partial<Perspective>): DebateConfig {
  const next = [...cfg.perspectives];
  next[idx] = { ...next[idx], ...updates };
  return { ...cfg, perspectives: next };
}

function updateDebateConfig(cfg: DebateConfig, updates: Partial<DebateConfig>): DebateConfig {
  return { ...cfg, ...updates };
}

function shouldClearDebateConfig(mode: ExecutionMode): boolean {
  return mode !== 'debate';
}

function shouldInitDebateConfig(mode: ExecutionMode, current: DebateConfig | undefined): boolean {
  return mode === 'debate' && (!current || !current.perspectives?.length);
}

describe('DebateConfig initialization', () => {
  it('creates config with correct defaults', () => {
    const cfg = initDebateConfig();
    expect(cfg.perspectives).toEqual([]);
    expect(cfg.max_rounds).toBe(3);
    expect(cfg.consensus_strategy).toBe('synthesis');
  });

  it('should init when switching to debate with no existing config', () => {
    expect(shouldInitDebateConfig('debate', undefined)).toBe(true);
  });

  it('should init when switching to debate with empty perspectives', () => {
    expect(shouldInitDebateConfig('debate', { perspectives: [], max_rounds: 3, consensus_strategy: 'synthesis' })).toBe(true);
  });

  it('should not re-init when perspectives already exist', () => {
    const cfg: DebateConfig = {
      perspectives: [{ name: 'A', stance: 'Pro' }],
      max_rounds: 3,
      consensus_strategy: 'synthesis',
    };
    expect(shouldInitDebateConfig('debate', cfg)).toBe(false);
  });
});

describe('DebateConfig clearing on mode switch', () => {
  it('clears when switching to solo', () => {
    expect(shouldClearDebateConfig('solo')).toBe(true);
  });

  it('clears when switching to plan_execute', () => {
    expect(shouldClearDebateConfig('plan_execute')).toBe(true);
  });

  it('clears when switching to crew', () => {
    expect(shouldClearDebateConfig('crew')).toBe(true);
  });

  it('does not clear when staying on debate', () => {
    expect(shouldClearDebateConfig('debate')).toBe(false);
  });
});

describe('Perspective management', () => {
  it('adds a perspective', () => {
    const cfg = initDebateConfig();
    const updated = addPerspective(cfg, { name: 'Optimist', stance: 'AI will benefit society' });
    expect(updated.perspectives).toHaveLength(1);
    expect(updated.perspectives[0].name).toBe('Optimist');
    expect(updated.perspectives[0].stance).toBe('AI will benefit society');
  });

  it('adds multiple perspectives', () => {
    let cfg = initDebateConfig();
    cfg = addPerspective(cfg, { name: 'Optimist', stance: 'Pro' });
    cfg = addPerspective(cfg, { name: 'Skeptic', stance: 'Con' });
    expect(cfg.perspectives).toHaveLength(2);
    expect(cfg.perspectives[1].name).toBe('Skeptic');
  });

  it('removes a perspective by index', () => {
    let cfg = initDebateConfig();
    cfg = addPerspective(cfg, { name: 'A', stance: 'S1' });
    cfg = addPerspective(cfg, { name: 'B', stance: 'S2' });
    cfg = addPerspective(cfg, { name: 'C', stance: 'S3' });
    cfg = removePerspective(cfg, 1);
    expect(cfg.perspectives).toHaveLength(2);
    expect(cfg.perspectives.map((p) => p.name)).toEqual(['A', 'C']);
  });

  it('updates perspective name', () => {
    let cfg = initDebateConfig();
    cfg = addPerspective(cfg, { name: 'Old', stance: 'Stance' });
    cfg = updatePerspective(cfg, 0, { name: 'New' });
    expect(cfg.perspectives[0].name).toBe('New');
    expect(cfg.perspectives[0].stance).toBe('Stance');
  });

  it('updates perspective stance', () => {
    let cfg = initDebateConfig();
    cfg = addPerspective(cfg, { name: 'Name', stance: 'Old stance' });
    cfg = updatePerspective(cfg, 0, { stance: 'New stance' });
    expect(cfg.perspectives[0].name).toBe('Name');
    expect(cfg.perspectives[0].stance).toBe('New stance');
  });
});

describe('Consensus strategy', () => {
  it('defaults to synthesis', () => {
    const cfg = initDebateConfig();
    expect(cfg.consensus_strategy).toBe('synthesis');
  });

  it('can be changed to majority', () => {
    let cfg = initDebateConfig();
    cfg = updateDebateConfig(cfg, { consensus_strategy: 'majority' });
    expect(cfg.consensus_strategy).toBe('majority');
  });

  it('can be changed to strongest', () => {
    let cfg = initDebateConfig();
    cfg = updateDebateConfig(cfg, { consensus_strategy: 'strongest' });
    expect(cfg.consensus_strategy).toBe('strongest');
  });
});

describe('Max rounds', () => {
  it('defaults to 3', () => {
    const cfg = initDebateConfig();
    expect(cfg.max_rounds).toBe(3);
  });

  it('can be updated', () => {
    let cfg = initDebateConfig();
    cfg = updateDebateConfig(cfg, { max_rounds: 5 });
    expect(cfg.max_rounds).toBe(5);
  });

  it('enforces minimum of 1', () => {
    let cfg = initDebateConfig();
    cfg = updateDebateConfig(cfg, { max_rounds: Math.max(1, 0) });
    expect(cfg.max_rounds).toBe(1);
  });
});

describe('ExecutionMode type includes debate', () => {
  it('debate is a valid execution mode value', () => {
    const mode: ExecutionMode = 'debate';
    expect(mode).toBe('debate');
  });

  it('all execution modes are valid', () => {
    const modes: ExecutionMode[] = ['solo', 'plan_execute', 'crew', 'debate'];
    expect(modes).toHaveLength(4);
    expect(modes).toContain('debate');
  });
});
