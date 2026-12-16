import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import apiClient from '../api/client';
import type { DeepAgentMessage, DeepAgentPlan } from '../api/deepAgent';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import PlanCard from '../components/deepAgent/PlanCard';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { waitingPlan } from './waitingPlan';

const TOOLS = [{ id: 't1', name: 'PowerPoint' }, { id: 't2', name: 'Web search' }];
const STEP = { step_number: 1, agent_id: 'a1', agent_name: 'Writer', description: 'Write it', expected_input: '' };
const planWith = (tools?: unknown) => ({ reasoning: 'r', steps: [{ ...STEP, ...(tools === undefined ? {} : { tools }) }] }) as DeepAgentPlan;

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
});

describe('a step of a plan', () => {
  it('names its extra tools', () => {
    render(<PlanCard plan={planWith(TOOLS)} isNewest />);
    expect(screen.getByText('Extra tools:').parentElement).toHaveTextContent('Extra tools: PowerPoint, Web search');
  });

  it.each([
    ['has none', []],
    ['is of an older plan', undefined],
    ['has null', null],
    ['has an empty entry', [null]],
    ['has no list', { id: 't1' }],
  ])('says nothing of tools when it %s', (_what, tools) => {
    render(<PlanCard plan={planWith(tools)} isNewest />);
    expect(screen.getByText('Write it')).toBeInTheDocument();
    expect(screen.queryByText(/Extra tools/)).not.toBeInTheDocument();
  });

  it('still shows a tool with an odd or missing name', () => {
    render(<PlanCard plan={planWith([{ id: 't1' }, { id: 't2', name: 7 }, { id: 't3', name: { en: 'Word' } }])} isNewest />);
    expect(screen.getByText('Extra tools:').parentElement).toHaveTextContent('Extra tools: t1, 7, { "en": "Word" }');
  });
});

describe('the extra tools of a stored plan', () => {
  const REFUSAL = 'This plan gives a step a tool that does not exist or that deep agents may not use. Please make a new plan.';
  const adapter = apiClient.defaults.adapter;
  const sent = new Map<string, { plan: DeepAgentPlan }>();
  let messages: Partial<DeepAgentMessage>[];
  let isRefused: boolean;

  /** The server, as far as these plans need it. */
  async function server(config: InternalAxiosRequestConfig) {
    const url = config.url ?? '';
    const reply = (data: unknown, status = 200) => ({ data, status, statusText: '', headers: {}, config });
    if (url === '/deep-agent/runs/start' || url === '/deep-agent/runs/resume') {
      sent.set(url, JSON.parse(config.data));
      if (!isRefused) return reply({ run_id: 'run-2', status: 'queued' });
      throw new AxiosError('Request failed with status code 403', 'ERR_BAD_REQUEST', config, {}, reply({ detail: REFUSAL, code: 'tool_not_allowed' }, 403));
    }
    if (url.endsWith('/status')) {
      return reply({ run_id: 'run-1', status: 'running', last_event: {
        type: 'execution_paused', paused_at_step: 1, remaining_steps: [], accumulated_context: '',
      } });
    }
    if (config.method === 'get' && url === '/deep-agent/conversations/A') {
      return reply({ ...waitingPlan(planWith(TOOLS)), messages: [...waitingPlan(planWith(TOOLS)).messages, ...messages] });
    }
    return reply({});
  }

  beforeEach(() => {
    sent.clear();
    [messages, isRefused] = [[], false];
    apiClient.defaults.adapter = server;
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));
  });

  afterEach(() => {
    act(() => useDeepAgentStore.getState().clear());
    apiClient.defaults.adapter = adapter;
    vi.unstubAllGlobals();
  });

  async function open() {
    render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
    await act(() => useDeepAgentStore.getState().loadConversation('A'));
    expect(screen.getByText('Extra tools:').parentElement).toHaveTextContent('PowerPoint, Web search');
  }

  const approve = () => userEvent.click(screen.getByRole('button', { name: 'Approve Plan' }));
  const answer = () => userEvent.type(screen.getByRole('textbox'), 'Athens{Enter}');
  const asked = { role: 'system', content: 'run-1', message_type: 'message', metadata: { type: 'run_id', run_id: 'run-1' } };

  it.each([
    ['approved', '/deep-agent/runs/start', [], approve],
    ['answered', '/deep-agent/runs/resume', [asked], answer],
  ])('are sent back when it is %s, and a refusal says why', async (_what, url, after, go) => {
    messages = after;
    isRefused = true;
    await open();
    await go();
    expect(sent.get(url)?.plan).toEqual(planWith(TOOLS));
    expect(await screen.findByRole('alert')).toHaveTextContent(REFUSAL);
  });
});
