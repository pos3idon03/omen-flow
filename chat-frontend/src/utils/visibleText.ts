/**
 * Characters that are drawn as nothing, as a plain space, or that change the order of the text:
 * control and format characters, all that Unicode lets a program leave out, and odd spaces.
 * Not the one that only gives the emoji before it its colours, as in "⚠️".
 */
const HIDDEN = /(?![ \n\t]|(?<=\p{Extended_Pictographic})\uFE0F)[\p{C}\p{Default_Ignorable_Code_Point}\p{Zl}\p{Zp}\p{Zs}⠀]/gu;

/** With more pieces than this the marks have no colour: each one is an element, and the page would get slow. */
export const MAX_PIECES = 1000;
export const HIDDEN_TITLE = 'A character that cannot be seen';
export const HIDDEN_LOOK = 'rounded border border-spotify-red/40 bg-spotify-red/10 px-0.5 font-mono text-spotify-white';

export interface TextPart {
  text: string;
  /** This stands for a character that could not be seen. */
  mark: boolean;
}

/** The text in pieces, with "[U+202E]" in the place of each character that cannot be seen. */
export function visibleParts(text: string): TextPart[] {
  const parts: TextPart[] = [];
  let from = 0;
  for (const found of text.matchAll(HIDDEN)) {
    if (found.index! > from) parts.push({ text: text.slice(from, found.index), mark: false });
    const code = found[0].codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0');
    parts.push({ text: `[U+${code}]`, mark: true });
    from = found.index! + found[0].length;
  }
  if (from < text.length) parts.push({ text: text.slice(from), mark: false });
  return parts;
}
