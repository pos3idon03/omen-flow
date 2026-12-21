import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import ToolInstructionsPage from '../pages/ToolInstructionsPage';
import apiClient from '../api/client';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';

const TOOL = {
  id: 'm', name: 'Tavily', description: '', instructions: '', source_tool: '', url: 'http://x/mcp', transport: 'http',
  has_api_key: false, tool_type: 'mcp', is_builtin: false, auth_method: 'none',
};
const addToast = vi.fn();
let posted: { url: string; body: unknown }[];
let put: { url: string; body: unknown }[];

function open(role = 'Builder', draft: () => Promise<unknown> = async () => ({ data: { formatted_text: '# Drafted' } })) {
  asRole(role);
  posted = [];
  put = [];
  vi.spyOn(apiClient, 'get').mockImplementation(async (url: string) => ({ data: url === '/tools' ? { tools: [TOOL] } : {} }));
  vi.spyOn(apiClient, 'post').mockImplementation(async (url: string, body?: unknown) => {
    posted.push({ url, body });
    return draft();
  });
  vi.spyOn(apiClient, 'put').mockImplementation(async (url: string, body?: unknown) => {
    put.push({ url, body });
    return { data: { ...TOOL, ...(body as object) } };
  });
  render(
    <MemoryRouter initialEntries={['/tools/m/instructions']}>
      <Routes><Route path="/tools/:id/instructions" element={<ToolInstructionsPage />} /></Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  useUIStore.setState({ toasts: [], addToast });
  addToast.mockClear();
});

it('drafts the instructions from the tools of the server, without any notes, for review', async () => {
  open();
  await userEvent.click(await screen.findByRole('button', { name: /Draft from the tools/ }));
  expect(posted).toEqual([{ url: '/tools/m/instructions/draft', body: undefined }]);
  const review = await screen.findByDisplayValue('# Drafted');
  await userEvent.type(review, '\nChecked.');
  await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /Update Instructions/ }));
  expect(put.at(-1)).toEqual({ url: '/tools/m', body: { instructions: '# Drafted\nChecked.' } });
});

it('tells why nothing was drafted', async () => {
  open('Builder', async () => { throw new Error('The server offers no tools, so there is nothing to write instructions about.'); });
  await userEvent.click(await screen.findByRole('button', { name: /Draft from the tools/ }));
  expect(addToast).toHaveBeenCalledWith('The server offers no tools, so there is nothing to write instructions about.', 'error');
});

it('is not offered to a viewer', async () => {
  open('Viewer');
  await screen.findByText(/Instructions Creator/);
  expect(screen.queryByRole('button', { name: /Draft from the tools/ })).not.toBeInTheDocument();
});
