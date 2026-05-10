import React from 'react';
import { describe, expect, it } from 'vitest';
import { render } from '@testing-library/react';
import ChatMarkdown from '../components/shared/ChatMarkdown';

describe('ChatMarkdown', () => {
  it('renders heading, lists, links, and emphasis', () => {
    const markdown = [
      '# Title',
      '## Section',
      '',
      'A paragraph with **bold** and *italic* and ~~strike~~.',
      '',
      '- [Docs](https://example.com/docs)',
      '- Item 2',
      '  - Nested item',
    ].join('\n');

    const { container } = render(<ChatMarkdown content={markdown} />);

    expect(container.querySelector('h1')?.textContent).toBe('Title');
    expect(container.querySelector('h2')?.textContent).toBe('Section');
    expect(container.querySelectorAll('ul li').length).toBeGreaterThanOrEqual(3);
    expect(container.querySelector('a')?.getAttribute('href')).toBe('https://example.com/docs');
    expect(container.querySelector('strong')?.textContent).toBe('bold');
    expect(container.querySelector('em')?.textContent).toBe('italic');
    expect(container.querySelector('del')?.textContent).toBe('strike');
  });

  it('renders code blocks, inline code, tables, and task lists', () => {
    const markdown = [
      'Inline `code` sample.',
      '',
      '```ts',
      'const x = 1;',
      '```',
      '',
      '| Name | Value |',
      '| ---- | ----- |',
      '| A    | 1     |',
      '',
      '- [x] done',
      '- [ ] pending',
    ].join('\n');

    const { container } = render(<ChatMarkdown content={markdown} />);

    expect(container.querySelector('pre code')?.textContent).toContain('const x = 1;');
    expect(container.querySelector('table')).toBeTruthy();
    expect(container.querySelectorAll('input[type="checkbox"]').length).toBe(2);
    expect(container.textContent).toContain('Inline');
    expect(container.textContent).toContain('code');
  });

  it('supports text alias prop and compact variant', () => {
    const { container } = render(<ChatMarkdown text="**Compact** markdown" variant="compact" />);
    expect(container.textContent).toContain('Compact');
    expect(container.firstElementChild?.className).toContain('text-xs');
  });
});
