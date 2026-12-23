import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const css = readFileSync('src/theme/theme.css', 'utf8');

type Rgb = [number, number, number];
/** The colours of one theme, by name (tests run in the folder of the app). */
const colours = (selector: string) => {
  const block = css.slice(css.indexOf(`${selector} {`)).split('\n}')[0];
  return Object.fromEntries(
    [...block.matchAll(/--([a-z-]+): (\d+) (\d+) (\d+);/g)].map(([, name, r, g, b]) => [name, [+r, +g, +b] as Rgb]),
  );
};
const themes = { light: colours(':root'), dark: colours("[data-theme='dark']") };

const light = (rgb: Rgb) => {
  const [r, g, b] = rgb.map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a: Rgb, b: Rgb) => {
  const [hi, lo] = [light(a), light(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

describe.each(Object.entries(themes))('the %s theme', (_, theme) => {
  const grounds = ['canvas', 'surface', 'surface-raised', 'surface-sunken'];
  const pairs = [
    ...['ink', 'ink-muted', 'ink-subtle', 'accent-ink', 'danger', 'warning', 'success', 'info'].flatMap((text) => grounds.map((g) => [text, g])),
    ...['danger', 'warning', 'success', 'info'].flatMap((s) => [[s, `${s}-soft`], ['ink', `${s}-soft`]]),
    ['accent-ink', 'accent-soft'], ['ink', 'accent-soft'], ['ink-muted', 'accent-soft'],
    ['on-accent', 'accent'], ['on-accent', 'accent-hover'], ['on-danger', 'danger-fill'], ['on-danger', 'danger-hover'],
  ];

  it.each(pairs)('the text %s can be read on %s', (text, ground) => {
    expect(ratio(theme[text], theme[ground])).toBeGreaterThanOrEqual(4.5);
  });

  it.each(['line-strong', 'focus', 'accent'])('%s can be seen as the edge of a control', (edge) => {
    for (const ground of ['canvas', 'surface']) expect(ratio(theme[edge], theme[ground])).toBeGreaterThanOrEqual(3);
  });
});

it('has the same colours in both themes', () => {
  expect(Object.keys(themes.dark)).toEqual(Object.keys(themes.light));
  expect(Object.keys(themes.light).length).toBeGreaterThan(25);
});

describe('pages take their colours from the theme', () => {
  const files = (dir: string): string[] => readdirSync(dir, { withFileTypes: true }).flatMap((f) => {
    if (f.isDirectory()) return ['__tests__', 'game', 'theme'].includes(f.name) ? [] : files(join(dir, f.name));
    return /\.tsx$/.test(f.name) && !f.name.includes('.test.') ? [join(dir, f.name)] : [];
  });
  // What a person picks for a position or a profile, and the floor of the office, look the same in both themes.
  const OWN = /IconPicker|ProfileSection|JobPosition|OfficePage/;
  const FIXED = /#[0-9a-fA-F]{6}\b|\b(?:bg|text|border|ring|from|to)-(?:slate|gray|red|orange|amber|yellow|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|pink)-\d+|\bbg-(?:white|black)\b|\btext-black\b/;

  it('names no colour of its own', () => {
    const found = files('src').filter((f) => !OWN.test(f)).flatMap((f) => readFileSync(f, 'utf8').split('\n')
      .filter((line) => FIXED.test(line)).map((line) => `${f}: ${line.trim()}`));
    expect(found).toEqual([]);
  });
});
