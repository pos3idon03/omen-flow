import { useEffect, type RefObject } from 'react';

/**
 * Gives each cell of a `table.table-cards` the name of its column, as `data-label`. On a phone the
 * stylesheet shows each row as a card and the header is hidden, so the card writes the name beside
 * each value. Tables are found under `root` as they appear, whichever page draws them.
 */
export function labelTableCells(table: HTMLTableElement) {
  const headerRow = table.tHead?.rows[table.tHead.rows.length - 1];
  if (!headerRow) return;

  const names: string[] = [];
  for (const th of Array.from(headerRow.cells)) {
    const name = (th.textContent ?? '').replace(/\s+/g, ' ').trim();
    for (let i = 0; i < th.colSpan; i++) names.push(name);
  }

  for (const body of Array.from(table.tBodies)) {
    for (const row of Array.from(body.rows)) {
      let column = 0;
      for (const cell of Array.from(row.cells)) {
        const name = cell.colSpan > 1 ? '' : (names[column] ?? '');
        if (cell.getAttribute('data-label') !== name) {
          if (name) cell.setAttribute('data-label', name);
          else cell.removeAttribute('data-label');
        }
        column += cell.colSpan;
      }
    }
  }
}

function labelAll(root: ParentNode) {
  root.querySelectorAll<HTMLTableElement>('table.table-cards').forEach(labelTableCells);
}

export function useTableCards(root: RefObject<HTMLElement>) {
  useEffect(() => {
    const element = root.current;
    if (!element) return;
    labelAll(element);
    // Rows come and go as data loads; setting an attribute is not a change of children, so this does not feed itself.
    const observer = new MutationObserver(() => labelAll(element));
    observer.observe(element, { childList: true, subtree: true, characterData: true });
    return () => observer.disconnect();
  }, [root]);
}
