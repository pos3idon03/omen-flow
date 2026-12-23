import { readFileSync } from 'node:fs';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ThemeToggle, { ThemeButton } from '../components/shared/ThemeToggle';
import { askFirst } from '../components/shared/askFirst';
import { startTheme, useTheme } from '../theme/theme';

let dark = false;
let systemChanged: () => void = () => {};
const shown = () => document.documentElement.dataset.theme;

beforeEach(() => {
  dark = false;
  localStorage.clear();
  vi.stubGlobal('matchMedia', () => ({
    get matches() { return dark; },
    addEventListener: (_: string, fn: () => void) => { systemChanged = fn; },
    removeEventListener: () => {},
  }));
  startTheme();
});

describe('the theme', () => {
  it('follows the system until a person chooses', async () => {
    expect(shown()).toBe('light');
    dark = true;
    systemChanged();
    expect(shown()).toBe('dark');

    render(<ThemeToggle />);
    await userEvent.click(screen.getByRole('radio', { name: 'Light' }));
    expect(shown()).toBe('light');
    systemChanged();
    expect(shown()).toBe('light');
  });

  it('is remembered, and set before the page is drawn', async () => {
    render(<ThemeToggle />);
    await userEvent.click(screen.getByRole('radio', { name: 'Dark' }));
    delete document.documentElement.dataset.theme;
    // The file that index.html loads first.
    new Function(readFileSync('public/theme.js', 'utf8'))();
    expect(shown()).toBe('dark');
  });

  it('is chosen with the arrow keys too', async () => {
    render(<ThemeToggle />);
    screen.getByRole('radio', { name: 'System' }).focus();
    await userEvent.keyboard('{ArrowLeft}');
    expect(screen.getByRole('radio', { name: 'Dark' })).toHaveFocus();
    expect(useTheme.getState().choice).toBe('dark');
  });

  it('is turned over with one button', async () => {
    render(<ThemeButton />);
    await userEvent.click(screen.getByRole('button', { name: 'Use the dark theme' }));
    expect(shown()).toBe('dark');
    expect(screen.getByRole('button', { name: 'Use the light theme' })).toBeInTheDocument();
  });

  it('still changes where nothing can be stored', async () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('full'); });
    render(<ThemeButton />);
    await userEvent.click(screen.getByRole('button'));
    expect(shown()).toBe('dark');
    vi.restoreAllMocks();
  });
});

describe('askFirst', () => {
  const ask = () => askFirst({ title: 'Delete this?', action: 'Delete', danger: true });

  it('says yes only for its own button', async () => {
    const answer = ask();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    expect(await answer).toBe(true);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('starts on Cancel, so that Enter deletes nothing', async () => {
    const answer = ask();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus());
    await userEvent.keyboard('{Enter}');
    expect(await answer).toBe(false);
  });

  it('Escape is a no', async () => {
    const answer = ask();
    await screen.findByRole('dialog', { name: 'Delete this?' });
    await userEvent.keyboard('{Escape}');
    expect(await answer).toBe(false);
  });
});
