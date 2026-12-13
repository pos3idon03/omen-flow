import { describe, expect, it } from 'vitest';
import { fitLabel } from '../game/fitLabel';

/** A label of which every letter is 10 wide. */
const label = () => {
  const l = { text: '', get width() { return l.text.length * 10; } };
  return l;
};

describe('the label of a canvas', () => {
  it('stays as it is when it fits', () => {
    const l = label();
    expect(fitLabel(l, 'Sales', 100)).toBe(false);
    expect(l.text).toBe('Sales');
  });

  it('is cut with an ellipsis, and then fits', () => {
    const l = label();
    expect(fitLabel(l, 'Procurement and Supply Chain', 100)).toBe(true);
    expect(l.text).toBe('Procureme…');
    expect(l.width).toBeLessThanOrEqual(100);
  });

  it('shows at least the ellipsis where there is almost no room', () => {
    const l = label();
    expect(fitLabel(l, 'Long name', 15)).toBe(true);
    expect(l.text).toBe('…');
  });
});
