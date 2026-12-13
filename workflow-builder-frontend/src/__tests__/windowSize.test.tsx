import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import RAGPage from '../pages/RAGPage';
import { listRAGStores } from '../api/rag';
import { asRole } from './asRole';

vi.mock('../api/rag', async (original) => ({ ...await original<object>(), listRAGStores: vi.fn() }));

const width = window.innerWidth;

beforeEach(() => { vi.resetModules(); });
afterEach(() => { window.innerWidth = width; });

it.each([[1024, false], [1279, false], [1280, true], [1920, true]])('a window of %i pixels begins with the menu open: %s', async (pixels, isOpen) => {
  window.innerWidth = pixels;
  const { useUIStore } = await import('../stores/uiStore');
  expect(useUIStore.getState().sidebarOpen).toBe(isOpen);
});

it('each button of a knowledge base that has only an icon has a name', async () => {
  asRole('Builder');
  vi.mocked(listRAGStores).mockResolvedValue([
    { id: 'g1', name: 'Laws', description: '', mode: 'graph', status: 'ready', created_at: '2026-12-01T10:00:00Z' } as never,
  ]);
  render(<MemoryRouter><RAGPage /></MemoryRouter>);
  expect(await screen.findByRole('button', { name: 'Open Laws' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Delete Laws' })).toBeInTheDocument();
});
