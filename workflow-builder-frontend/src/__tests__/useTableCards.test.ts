import { describe, it, expect } from 'vitest';
import { labelTableCells } from '../hooks/useTableCards';

function table(html: string): HTMLTableElement {
  const div = document.createElement('div');
  div.innerHTML = `<table class="table-cards">${html}</table>`;
  return div.querySelector('table')!;
}

describe('labelTableCells', () => {
  it('names each cell after its column', () => {
    const t = table(`
      <thead><tr><th><input type="checkbox"></th><th>Name</th><th> Date
        Created </th><th></th></tr></thead>
      <tbody><tr><td></td><td>a</td><td>b</td><td>x</td></tr></tbody>`);
    labelTableCells(t);
    const cells = Array.from(t.tBodies[0].rows[0].cells);
    expect(cells.map((c) => c.getAttribute('data-label'))).toEqual([null, 'Name', 'Date Created', null]);
  });

  it('leaves a cell across the table unnamed and counts spans', () => {
    const t = table(`
      <thead><tr><th colspan="2">Model</th><th>Cost</th></tr></thead>
      <tbody>
        <tr><td colspan="3">Nothing yet</td></tr>
        <tr><td>a</td><td>b</td><td>c</td></tr>
      </tbody>`);
    labelTableCells(t);
    expect(t.tBodies[0].rows[0].cells[0].hasAttribute('data-label')).toBe(false);
    expect(Array.from(t.tBodies[0].rows[1].cells).map((c) => c.dataset.label)).toEqual(['Model', 'Model', 'Cost']);
  });
});
