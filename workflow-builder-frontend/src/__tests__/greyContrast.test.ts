import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

/** The colours of the app (tests run in the folder of the app), read from the tailwind file that builds the pages. */
const config = readFileSync('tailwind.config.js', 'utf8');
const colour = (name: string) => {
  const hit = new RegExp(`['"]?${name}['"]?:\\s*'(#[0-9A-Fa-f]{6})'`).exec(config);
  if (!hit) throw new Error(`no colour ${name}`);
  return hit[1];
};

const light = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a: string, b: string) => {
  const [hi, lo] = [light(a), light(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

describe('grey text can be read', () => {
  // Pages, cards, and the fields and chips that are drawn in the grey of the borders.
  const grounds = ['black', 'darkgray', 'gray'];

  it.each(['lightgray', 'silver'])('%s reaches 4.5:1 on every ground', (text) => {
    for (const ground of grounds) {
      expect(ratio(colour(text), colour(ground)), `${text} on ${ground}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it('the lighter grey stays lighter than the darker one, and both stay lighter than the text', () => {
    expect(light(colour('lightgray'))).toBeGreaterThan(light(colour('silver')));
    expect(light(colour('silver'))).toBeGreaterThan(light(colour('white')));
  });

  it('the grey of lines, which is not text, keeps its soft look', () => {
    expect(colour('line')).toBe('#9CA3AF');
  });
});
