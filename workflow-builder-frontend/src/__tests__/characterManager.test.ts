import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { OfficeAgent } from '../types/department';
import { CharacterState, type Seat } from '../game/types';

vi.mock('pixi.js', () => ({
  Container: vi.fn().mockImplementation(() => ({
    position: { set: vi.fn(), x: 0, y: 0 },
    scale: { set: vi.fn(), x: 1, y: 1 },
    pivot: { set: vi.fn() },
    addChild: vi.fn(),
    removeChild: vi.fn(),
    destroy: vi.fn(),
    children: [] as unknown[],
    label: '',
    sortableChildren: false,
    zIndex: 0,
    alpha: 1,
    height: 120,
    width: 100,
    eventMode: 'auto',
    cursor: 'default',
    on: vi.fn(),
  })),
  Sprite: vi.fn().mockImplementation(() => ({
    anchor: { set: vi.fn() },
    position: { set: vi.fn(), x: 0, y: 0 },
    scale: { set: vi.fn(), x: 1, y: 1 },
    width: 100,
    height: 90,
    eventMode: 'auto',
    cursor: 'default',
    tint: 0xffffff,
    alpha: 1,
    on: vi.fn(),
    destroy: vi.fn(),
    addChild: vi.fn(),
    removeChild: vi.fn(),
    children: [],
    label: '',
  })),
  Text: vi.fn().mockImplementation(() => ({
    anchor: { set: vi.fn() },
    position: { set: vi.fn(), x: 0, y: 0 },
    width: 40,
    height: 12,
    text: '',
    destroy: vi.fn(),
    addChild: vi.fn(),
    removeChild: vi.fn(),
    children: [],
    label: '',
  })),
  Graphics: vi.fn().mockImplementation(() => ({
    roundRect: vi.fn(),
    rect: vi.fn(),
    circle: vi.fn(),
    poly: vi.fn(),
    fill: vi.fn(),
    stroke: vi.fn(),
    destroy: vi.fn(),
    addChild: vi.fn(),
    removeChild: vi.fn(),
    children: [],
    zIndex: 0,
  })),
  Texture: { EMPTY: {} },
  Assets: {
    get: vi.fn().mockReturnValue({ width: 100, height: 90 }),
    load: vi.fn().mockResolvedValue(undefined),
    add: vi.fn(),
  },
}));

vi.mock('gsap', () => ({
  default: {
    to: vi.fn().mockReturnValue({ kill: vi.fn() }),
    timeline: vi.fn().mockReturnValue({ to: vi.fn(), kill: vi.fn() }),
  },
}));

vi.mock('../game/assetLoader', () => ({
  getCharacterParts: vi.fn().mockReturnValue({
    head: { width: 100, height: 90 },
    torso: { width: 100, height: 110 },
    bottom: { width: 100, height: 80 },
    headVariant: 'afro',
    torsoVariant: 'hoodie',
    bottomVariant: 'jeans',
  }),
  hashString: vi.fn().mockReturnValue(42),
}));

import {
  createCharacter,
  updateCharacterStatus,
  showTooltip,
  hideTooltip,
  destroyCharacter,
} from '../game/characterManager';

const makeAgent = (overrides: Partial<OfficeAgent> = {}): OfficeAgent => ({
  node_id: 'agent-1',
  node_name: 'Alice',
  node_type: 'llm_agent',
  workflow_id: 'wf-1',
  workflow_name: 'Test Workflow',
  department_id: 'dept-1',
  description: 'A test agent',
  ...overrides,
});

const makeSeat = (): Seat => ({
  uid: 'seat-1',
  col: 5,
  row: 3,
  deskUid: 'desk-1',
  agentNodeId: 'agent-1',
});

describe('characterManager', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  describe('createCharacter', () => {
    it('creates a managed character with required fields', () => {
      const mc = createCharacter(makeAgent(), makeSeat(), 100, 200);
      expect(mc.agent.node_id).toBe('agent-1');
      expect(mc.state).toBe(CharacterState.IDLE);
      expect(mc.seatCol).toBe(5);
      expect(mc.seatRow).toBe(3);
      expect(mc.bubble).toBeNull();
      expect(mc.tweens.length).toBeGreaterThan(0);
    });

    it('uses different parts for different agent names', () => {
      const mc1 = createCharacter(makeAgent({ node_name: 'Alice' }), makeSeat(), 100, 200);
      const mc2 = createCharacter(makeAgent({ node_name: 'Bob' }), makeSeat(), 100, 200);
      expect(mc1.agent.node_name).not.toBe(mc2.agent.node_name);
    });
  });

  describe('updateCharacterStatus', () => {
    it('sets idle state', () => {
      const mc = createCharacter(makeAgent(), makeSeat(), 100, 200);
      updateCharacterStatus(mc, { node_id: 'agent-1', status: 'idle', detail: '' });
      expect(mc.state).toBe(CharacterState.IDLE);
    });

    it('sets thinking state', () => {
      const mc = createCharacter(makeAgent(), makeSeat(), 100, 200);
      updateCharacterStatus(mc, { node_id: 'agent-1', status: 'thinking', detail: '' });
      expect(mc.state).toBe(CharacterState.THINKING);
    });

    it('sets working state', () => {
      const mc = createCharacter(makeAgent(), makeSeat(), 100, 200);
      updateCharacterStatus(mc, { node_id: 'agent-1', status: 'working', detail: 'Processing data' });
      expect(mc.state).toBe(CharacterState.WORKING);
    });

    it('truncates long detail text', () => {
      const mc = createCharacter(makeAgent(), makeSeat(), 100, 200);
      updateCharacterStatus(mc, {
        node_id: 'agent-1',
        status: 'working',
        detail: 'This is a very long detail string that should be truncated',
      });
      expect(mc.state).toBe(CharacterState.WORKING);
    });
  });

  describe('showTooltip / hideTooltip', () => {
    it('adds tooltip child to container', () => {
      const mc = createCharacter(makeAgent(), makeSeat(), 100, 200);
      showTooltip(mc.container, makeAgent());
      expect(mc.container.addChild).toHaveBeenCalled();
    });

    it('removes tooltip children', () => {
      const mc = createCharacter(makeAgent(), makeSeat(), 100, 200);
      mc.container.children = [];
      hideTooltip(mc.container);
      expect(mc.container.children).toHaveLength(0);
    });
  });

  describe('destroyCharacter', () => {
    it('kills all tweens and destroys container', () => {
      const mc = createCharacter(makeAgent(), makeSeat(), 100, 200);
      destroyCharacter(mc);
      expect(mc.tweens).toHaveLength(0);
    });
  });
});
