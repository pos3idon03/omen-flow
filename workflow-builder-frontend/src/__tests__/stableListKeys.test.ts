import { describe, it, expect } from 'vitest';
import type { CrewMember, CrewConfig, Perspective, DebateConfig } from '../types/node';

function makeCrewMember(overrides: Partial<CrewMember> = {}): CrewMember {
  return { _uid: crypto.randomUUID(), name: '', role: '', tools: [], ...overrides };
}

function makePerspective(overrides: Partial<Perspective> = {}): Perspective {
  return { _uid: crypto.randomUUID(), name: '', stance: '', ...overrides };
}

function backfillUids<T extends { _uid?: string }>(items: T[]): T[] {
  return items.map((item) => (item._uid ? item : { ...item, _uid: crypto.randomUUID() }));
}

describe('CrewMember stable keys via _uid', () => {
  it('newly created member gets a _uid', () => {
    const m = makeCrewMember({ name: 'Alice' });
    expect(m._uid).toBeDefined();
    expect(typeof m._uid).toBe('string');
    expect(m._uid!.length).toBeGreaterThan(0);
  });

  it('each member gets a unique _uid', () => {
    const a = makeCrewMember({ name: 'Alice' });
    const b = makeCrewMember({ name: 'Bob' });
    expect(a._uid).not.toBe(b._uid);
  });

  it('_uid survives update-by-spread', () => {
    const original = makeCrewMember({ name: 'Alice', role: 'Dev' });
    const uid = original._uid;
    const updated = { ...original, name: 'Alice Updated' };
    expect(updated._uid).toBe(uid);
  });

  it('removing first member preserves remaining UIDs', () => {
    const members: CrewMember[] = [
      makeCrewMember({ name: 'Alice' }),
      makeCrewMember({ name: 'Bob' }),
      makeCrewMember({ name: 'Carol' }),
    ];
    const uids = members.map((m) => m._uid);
    const afterRemove = members.filter((_, i) => i !== 0);
    expect(afterRemove).toHaveLength(2);
    expect(afterRemove[0]._uid).toBe(uids[1]);
    expect(afterRemove[1]._uid).toBe(uids[2]);
  });

  it('removing middle member preserves surrounding UIDs', () => {
    const members: CrewMember[] = [
      makeCrewMember({ name: 'Alice' }),
      makeCrewMember({ name: 'Bob' }),
      makeCrewMember({ name: 'Carol' }),
    ];
    const uids = members.map((m) => m._uid);
    const afterRemove = members.filter((_, i) => i !== 1);
    expect(afterRemove).toHaveLength(2);
    expect(afterRemove[0]._uid).toBe(uids[0]);
    expect(afterRemove[1]._uid).toBe(uids[2]);
  });

  it('removing last member preserves remaining UIDs', () => {
    const members: CrewMember[] = [
      makeCrewMember({ name: 'Alice' }),
      makeCrewMember({ name: 'Bob' }),
    ];
    const uids = members.map((m) => m._uid);
    const afterRemove = members.filter((_, i) => i !== 1);
    expect(afterRemove).toHaveLength(1);
    expect(afterRemove[0]._uid).toBe(uids[0]);
  });

  it('removing all members results in empty array', () => {
    const members: CrewMember[] = [makeCrewMember({ name: 'Only' })];
    const afterRemove = members.filter((_, i) => i !== 0);
    expect(afterRemove).toHaveLength(0);
  });
});

describe('Perspective stable keys via _uid', () => {
  it('newly created perspective gets a _uid', () => {
    const p = makePerspective({ name: 'Optimist' });
    expect(p._uid).toBeDefined();
    expect(typeof p._uid).toBe('string');
  });

  it('removing first perspective preserves remaining UIDs', () => {
    const perspectives: Perspective[] = [
      makePerspective({ name: 'Pro' }),
      makePerspective({ name: 'Con' }),
    ];
    const uid1 = perspectives[1]._uid;
    const afterRemove = perspectives.filter((_, i) => i !== 0);
    expect(afterRemove).toHaveLength(1);
    expect(afterRemove[0]._uid).toBe(uid1);
    expect(afterRemove[0].name).toBe('Con');
  });
});

describe('UID backfill for legacy items', () => {
  it('assigns _uid to items loaded without one', () => {
    const legacy: CrewMember[] = [
      { name: 'Alice', role: 'Dev', tools: [] },
      { name: 'Bob', role: 'QA', tools: [] },
    ];
    expect(legacy[0]._uid).toBeUndefined();
    const backfilled = backfillUids(legacy);
    expect(backfilled[0]._uid).toBeDefined();
    expect(backfilled[1]._uid).toBeDefined();
    expect(backfilled[0]._uid).not.toBe(backfilled[1]._uid);
  });

  it('preserves existing _uid during backfill', () => {
    const existing: CrewMember[] = [
      { _uid: 'keep-me', name: 'Alice', role: 'Dev', tools: [] },
      { name: 'Bob', role: 'QA', tools: [] },
    ];
    const backfilled = backfillUids(existing);
    expect(backfilled[0]._uid).toBe('keep-me');
    expect(backfilled[1]._uid).toBeDefined();
    expect(backfilled[1]._uid).not.toBe('keep-me');
  });

  it('backfilled Perspectives can be filtered correctly', () => {
    const legacy: Perspective[] = [
      { name: 'A', stance: 'For' },
      { name: 'B', stance: 'Against' },
      { name: 'C', stance: 'Neutral' },
    ];
    const backfilled = backfillUids(legacy);
    const uidB = backfilled[1]._uid;
    const afterRemoveFirst = backfilled.filter((_, i) => i !== 0);
    expect(afterRemoveFirst[0]._uid).toBe(uidB);
    expect(afterRemoveFirst[0].name).toBe('B');
  });
});
