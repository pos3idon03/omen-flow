import { beforeEach, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import PositionChatPage from '../pages/PositionChatPage';
import { getJobPosition } from '../api/jobPositions';
import { listWorkflows } from '../api/workflows';
import { emptyPage } from './chatPage';

vi.mock('../api/jobPositions', () => ({ getJobPosition: vi.fn() }));
vi.mock('../api/workflows', () => ({ listWorkflows: vi.fn() }));
vi.mock('../components/chat/ChatView', () => ({ default: () => null }));

const give = new Map<string, () => void>();

beforeEach(() => {
  emptyPage();
  vi.mocked(getJobPosition).mockImplementation((id) => new Promise((resolve) => {
    give.set(id, () => resolve({ id, name: `Position ${id}`, description: '', workflows: [], agents: [] } as never));
  }));
  vi.mocked(listWorkflows).mockImplementation(async (id) => [{ id: `wf-${id}`, name: `Workflow of ${id}` }] as never);
});

it('offers only the work of the position that is open, also when an earlier one answers last', async () => {
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={['/chat/a']}>
      <Link to="/chat/b">To b</Link>
      <Routes><Route path="/chat/:positionId" element={<PositionChatPage />} /></Routes>
    </MemoryRouter>,
  );
  await user.click(screen.getByText('To b'));
  await act(async () => give.get('b')!());
  await act(async () => give.get('a')!());
  expect(screen.getByText('Position b')).toBeInTheDocument();
  expect(screen.queryByText('Position a')).not.toBeInTheDocument();
  await user.click(screen.getByText(/auto|all workflows|select/i));
  expect(screen.getByText('Workflow of b')).toBeInTheDocument();
});
