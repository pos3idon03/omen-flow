import { describe, it, expect } from 'vitest';
import { getJobIcon, getIconColorHex } from '../utils/jobIcons';
import { Briefcase, Code, Brain, Shield } from 'lucide-react';

describe('getJobIcon', () => {
  it('returns the correct icon for known names', () => {
    expect(getJobIcon('Code')).toBe(Code);
    expect(getJobIcon('Brain')).toBe(Brain);
    expect(getJobIcon('Shield')).toBe(Shield);
    expect(getJobIcon('Briefcase')).toBe(Briefcase);
  });

  it('returns Briefcase for unknown icon names', () => {
    expect(getJobIcon('NonExistentIcon')).toBe(Briefcase);
  });

  it('returns Briefcase for empty string', () => {
    expect(getJobIcon('')).toBe(Briefcase);
  });

  it('is case-sensitive', () => {
    expect(getJobIcon('code')).toBe(Briefcase);
    expect(getJobIcon('CODE')).toBe(Briefcase);
  });
});

describe('getIconColorHex', () => {
  it('returns the correct hex for known Tailwind classes', () => {
    expect(getIconColorHex('bg-blue-500')).toBe('#3b82f6');
    expect(getIconColorHex('bg-emerald-500')).toBe('#10b981');
    expect(getIconColorHex('bg-red-500')).toBe('#ef4444');
    expect(getIconColorHex('bg-slate-500')).toBe('#64748b');
  });

  it('falls back to slate hex for unknown classes', () => {
    expect(getIconColorHex('bg-unknown-999')).toBe('#64748b');
    expect(getIconColorHex('')).toBe('#64748b');
  });
});
