import Markdown, { defaultUrlTransform } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { HIDDEN_LOOK, HIDDEN_TITLE, MAX_PIECES, visibleParts } from './visibleText';

/** What is used here of a node of the parsed text. */
interface Node {
  type: string;
  value?: string;
  children?: Node[];
  url?: string;
  title?: string | null;
  /** What stands behind the language of a block of code. */
  meta?: string | null;
  /** One for each column in the header of a table. */
  align?: unknown[];
  tagName?: string;
  properties?: Record<string, unknown>;
}

function marked(value: string): Node[] {
  const parts = visibleParts(value.replace(/\r\n/g, '\n'));
  if (parts.length > MAX_PIECES) return [{ type: 'text', value: parts.map((part) => part.text).join('') }];
  return parts.map(({ text, mark }) => {
    const node = { type: 'text', value: text };
    if (!mark) return node;
    return { type: 'element', tagName: 'span', properties: { title: HIDDEN_TITLE, className: HIDDEN_LOOK }, children: [node] };
  });
}

/** For `rehypePlugins`: marks what cannot be seen, as `VisibleText` does. HTML is still "raw" here, and becomes text later. */
export function markHidden() {
  return function mark(node: Node) {
    node.children = node.children?.flatMap((child) => {
      if (child.type === 'text' || child.type === 'raw') return marked(child.value ?? '');
      mark(child);
      return child;
    });
  };
}

function hides(node: Node): boolean {
  return node.type === 'definition'
    || node.type === 'footnoteDefinition'
    || !!node.title
    || !!node.meta
    || (!!node.url && !defaultUrlTransform(node.url))
    || (node.type === 'table' && !!node.children?.some((row) => (row.children?.length ?? 0) > (node.align?.length ?? 0)))
    || !!node.children?.some(hides);
}

/** Whether the text has something that its formatted view drops, or can drop. Not everything: a list, for example, counts on by itself. */
export function mayLeaveOut(text: string): boolean {
  let found = false;
  // Not an element on the page: it only reads the text, with the parser that shows it.
  Markdown({ children: text, remarkPlugins: [remarkGfm, () => (tree: Node) => { found = hides(tree); }] });
  return found;
}
