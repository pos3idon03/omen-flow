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

/** What `text-*` is for these colours: the `textColor` of the file, which backgrounds and borders do not use. */
const textColors = () => {
  const block = /textColor:\s*\{([^}]*)\}/.exec(config)?.[1] ?? '';
  return [...block.matchAll(/'([a-z-]+-?\d*)':\s*'(#[0-9A-Fa-f]{6})'/g)].map(([, name, hex]) => [name, hex] as const);
};
const mix = (fg: string, bg: string, alpha: number) =>
  '#' + [1, 3, 5].map((i) => Math.round(parseInt(fg.slice(i, i + 2), 16) * alpha + parseInt(bg.slice(i, i + 2), 16) * (1 - alpha)).toString(16).padStart(2, '0')).join('');

describe('amber, yellow, orange, red and green text can be read', () => {
  const wanted = ['spotify-red', 'spotify-yellow', 'spotify-green-light', 'amber-400', 'yellow-400', 'orange-400', 'red-400', 'green-400'];

  it('has its own text colour for each of them', () => {
    expect(textColors().map(([name]) => name)).toEqual(expect.arrayContaining(wanted));
  });

  it('reaches 4.5:1 on the page, the cards, the fields and on the tinted chips of the same family', () => {
    const tints = ['#F59B23', '#EAB308', '#EF4444', '#22C55E'].map((tint) => mix(tint, colour('darkgray'), 0.2));
    for (const [name, hex] of textColors()) {
      for (const ground of [colour('black'), colour('darkgray'), colour('gray'), ...tints]) {
        expect(ratio(hex, ground), `${name} on ${ground}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it('the brand violet used as a text colour on hover is readable too', () => {
    expect(ratio(textColors().find(([name]) => name === 'spotify-green-light')![1], colour('black'))).toBeGreaterThanOrEqual(4.5);
  });
});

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
