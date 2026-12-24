export interface DiffPart {
  kind: 'same' | 'old' | 'new';
  text: string;
}

const WORDS = /\s+|[\p{L}\p{N}_]+|[^\s\p{L}\p{N}_]/gu;
/** Of the table below. Two texts that differ in more than this are said to be replaced from there to there. */
const MAX_CELLS = 1_000_000;
/** The part of the longer text that must be the same, so that single words are worth showing. */
const ALIKE = 0.4;
const AROUND = 60;

const sizeOf = (words: string[]) => words.reduce((sum, word) => sum + word.trim().length, 0);

/** The words that differ between two texts, in their order. Null when they have little in common. */
export function diffOf(before: string, after: string): DiffPart[] | null {
  const a = before.match(WORDS) ?? [];
  const b = after.match(WORDS) ?? [];
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start += 1;
  let end = 0;
  while (end < a.length - start && end < b.length - start && a[a.length - 1 - end] === b[b.length - 1 - end]) end += 1;

  const parts: DiffPart[] = [];
  const add = (kind: DiffPart['kind'], text: string) => {
    const last = parts[parts.length - 1];
    if (last?.kind === kind) last.text += text;
    else if (text) parts.push({ kind, text });
  };
  const [x, y] = [a.slice(start, a.length - end), b.slice(start, b.length - end)];
  const common: string[] = [...a.slice(0, start), ...a.slice(a.length - end)];
  add('same', a.slice(0, start).join(''));
  if (x.length * y.length > MAX_CELLS) {
    add('old', x.join(''));
    add('new', y.join(''));
  } else {
    // How many words the rest of both has in common, from each pair of places.
    const width = y.length + 1;
    const table = new Uint32Array((x.length + 1) * width);
    for (let i = x.length - 1; i >= 0; i -= 1) {
      for (let j = y.length - 1; j >= 0; j -= 1) {
        table[i * width + j] = x[i] === y[j]
          ? table[(i + 1) * width + j + 1] + 1
          : Math.max(table[(i + 1) * width + j], table[i * width + j + 1]);
      }
    }
    let [i, j] = [0, 0];
    while (i < x.length || j < y.length) {
      if (i < x.length && j < y.length && x[i] === y[j]) {
        common.push(x[i]);
        add('same', x[i]);
        i += 1;
        j += 1;
      } else if (j === y.length || (i < x.length && table[(i + 1) * width + j] >= table[i * width + j + 1])) {
        add('old', x[i]);
        i += 1;
      } else {
        add('new', y[j]);
        j += 1;
      }
    }
  }
  add('same', a.slice(a.length - end).join(''));
  return sizeOf(common) >= ALIKE * Math.max(sizeOf(a), sizeOf(b)) ? parts : null;
}

/** With only a few words of what is the same around each difference. */
export function shorten(parts: DiffPart[]): DiffPart[] {
  return parts.map(({ kind, text }, index) => {
    const isFirst = index === 0;
    const isLast = index === parts.length - 1;
    if (kind !== 'same' || text.length <= AROUND * 3) return { kind, text };
    // Whole words only.
    const head = isFirst ? '' : text.slice(0, AROUND).replace(/\S+$/, '').trimEnd();
    const tail = isLast ? '' : text.slice(-AROUND).replace(/^\S+/, '').trimStart();
    return { kind, text: `${head}${isFirst ? '' : ' '}…${isLast ? '' : ' '}${tail}` };
  });
}
