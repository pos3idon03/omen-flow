import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import ToolInstructionsPage from '../pages/ToolInstructionsPage';
import ToolsPage from '../pages/ToolsPage';
import LLMComparePage from '../pages/LLMComparePage';
import apiClient from '../api/client';
import { useLLMCompareStore, type ToolCallEntry } from '../stores/llmCompareStore';
import { asRole } from './asRole';

const NOT_RUN = "'send_mail' needs a reviewer, so it is not run here. Try it in a conversation with its agent, where a reviewer is asked.";
const TOOL = {
  id: 'm', name: 'mail', description: '', instructions: '', source_tool: 'mail', url: 'http://x/mcp', transport: 'http',
  has_api_key: false, tool_type: 'mcp', is_builtin: false, auth_method: 'none',
};

function open(path: string, route: string, page: JSX.Element, answers: Record<string, unknown>) {
  asRole('Builder');
  const answer = async (url: string) => ({ data: { '/tools': { tools: [TOOL] }, ...answers }[url] ?? [] });
  vi.spyOn(apiClient, 'get').mockImplementation(answer);
  vi.spyOn(apiClient, 'post').mockImplementation(answer);
  render(<MemoryRouter initialEntries={[path]}><Routes><Route path={route} element={page} /></Routes></MemoryRouter>);
}

it('says at the step of the playground why the tool was not run, in lines that fit', async () => {
  open('/tools', '/tools', <ToolsPage />, {
    '/tools/m/playground': {
      plan: '', thinking: '', final_answer: '', success: false, error: null,
      steps: [{ tool_name: 'send_mail', tool_args: {}, result: null, success: false, error: NOT_RUN }],
    },
  });
  await userEvent.click((await screen.findAllByTitle('Playground'))[0]);
  await userEvent.type(screen.getByPlaceholderText(/Describe what you want to test/), 'Write to Ann');
  await userEvent.click(screen.getByRole('button', { name: 'Run' }));
  // Without wrapping, the end of the sentence is outside the box.
  expect(await screen.findByText(NOT_RUN)).toHaveClass('whitespace-pre-wrap');
});

it('says in the result of the instruction test why the tool was not run', async () => {
  open('/tools/m/instructions', '/tools/:id/instructions', <ToolInstructionsPage />, {
    '/tools/m/instructions/mcp-tools': { tools: [{ name: 'send_mail', description: '' }] },
    '/tools/m/instructions/mcp-tools/send_mail/schema': { tool_name: 'send_mail', description: '', input_schema: {} },
    '/tools/m/instructions/mcp-tools/invoke': { success: false, result: null, error: NOT_RUN },
  });
  await userEvent.click(await screen.findByRole('button', { name: 'List Tools' }));
  await userEvent.click(await screen.findByRole('button', { name: 'send_mail' }));
  await userEvent.click(await screen.findByRole('button', { name: 'Trigger Tool' }));
  expect(await screen.findByText(`"${NOT_RUN}"`)).toBeInTheDocument();
});

function compareWith(call: ToolCallEntry) {
  const { slots } = useLLMCompareStore.getState();
  useLLMCompareStore.setState({
    slots: [{ configId: 'c', messages: [{ role: 'assistant', content: '', toolCalls: [call] }], streaming: false, error: null }, slots[1], slots[2]],
  });
  open('/llm-compare', '/llm-compare', <LLMComparePage />, {});
}

it('shows a short answer of a tool in the comparison without a click, and does not call it completed', () => {
  compareWith({ name: 'send_mail', args: {}, result: NOT_RUN });
  expect(screen.getByText(NOT_RUN)).toHaveClass('whitespace-pre-wrap');
  expect(screen.queryByText('completed')).not.toBeInTheDocument();
});

it('keeps a long answer of a tool in the comparison closed until it is opened', async () => {
  const long = 'word '.repeat(200).trim();
  compareWith({ name: 'search', args: {}, result: long });
  expect(screen.queryByText(long)).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: /search/ }));
  expect(screen.getByText(long)).toBeInTheDocument();
});
