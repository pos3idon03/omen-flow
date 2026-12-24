import { expect, it } from 'vitest';
import { diffOf, shorten } from '../utils/textDiff';

const told = (before: string, after: string) => diffOf(before, after)?.map(({ kind, text }) => `${kind}:${text}`);

it('finds the words that differ', () => {
  expect(told('Write at most 200 words.', 'Write at most 100 words.')).toEqual(['same:Write at most ', 'old:200', 'new:100', 'same: words.']);
  expect(told('One. Two.', 'One. Two. Three.')).toEqual(['same:One. Two.', 'new: Three.']);
});

it('gives both texts back, whatever has changed', () => {
  const [before, after] = ['a b c d e f g\nh i', 'a x c d f g\nh, i j'];
  const parts = diffOf(before, after)!;
  expect(parts.filter(({ kind }) => kind !== 'new').map(({ text }) => text).join('')).toBe(before);
  expect(parts.filter(({ kind }) => kind !== 'old').map(({ text }) => text).join('')).toBe(after);
});

it('says nothing about texts that have little in common', () => {
  expect(diffOf('Markdown', 'Text')).toBeNull();
  expect(diffOf('Find the order by its number.', 'Draw a house with a garden')).toBeNull();
});

it('is quick with very long texts', () => {
  const long = Array.from({ length: 20_000 }, (_, n) => `w${n}`).join(' ');
  const start = performance.now();
  diffOf(`a ${long} b`, `c ${long.replace(/7/g, '8')} d`);
  expect(performance.now() - start).toBeLessThan(1000);
});

it('leaves out what is the same, but not what is beside a difference', () => {
  const same = 'word '.repeat(100);
  const short = shorten(diffOf(`${same}old ${same}`, `${same}new ${same}`)!);
  expect(short.map(({ kind }) => kind)).toEqual(['same', 'old', 'new', 'same']);
  expect(short[0].text).toMatch(/^… (word )+$/);
  expect(short[3].text).toMatch(/^( word)+ …$/);
  expect(short[0].text.length).toBeLessThan(100);
});
