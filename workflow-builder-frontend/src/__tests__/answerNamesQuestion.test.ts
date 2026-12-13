import { describe, it, expect, vi, afterEach } from 'vitest';
import { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import apiClient from '../api/client';
import { resumeAgentChat } from '../api/agents';
import { resumeRun, startRun } from '../api/runs';
import { notShownBody, openQuestion } from './approvalRow';

const adapter = apiClient.defaults.adapter;
const refusal = notShownBody(openQuestion({ to: 'board' }));

describe('an answer names the question on the screen', () => {
  afterEach(() => {
    apiClient.defaults.adapter = adapter;
    vi.restoreAllMocks();
  });

  it('in /runs/resume, and never in /runs/start', async () => {
    const post = vi.spyOn(apiClient, 'post').mockResolvedValue({ data: {} });
    await resumeRun('wf', 't', 'approved', undefined, 'i1');
    await startRun('wf', 'Hello', 't');
    expect(post.mock.calls[0]).toMatchObject(['/runs/resume', { input: 'approved', interrupt_id: 'i1' }]);
    expect(post.mock.calls[1][1]).not.toHaveProperty('interrupt_id');
  });

  it('in the resume of an agent chat, whose refusal brings the open question', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify(refusal), { status: 409, headers: { 'Content-Type': 'application/json' } }),
    );
    const onError = vi.fn();
    resumeAgentChat('a', 't', 'approved', undefined, vi.fn(), onError, vi.fn(), 'i1');
    expect(JSON.parse(fetchSpy.mock.calls[0][1]!.body as string)).toEqual({ decision: 'approved', interrupt_id: 'i1' });
    await vi.waitFor(() => expect(onError).toHaveBeenCalled());
    expect(onError.mock.calls[0][0]).toMatchObject({
      message: refusal.detail, code: 'question_not_shown', question: { interrupt_id: 'i-open' },
    });
  });

  it('and a refused request keeps the open question', async () => {
    apiClient.defaults.adapter = async (config) => {
      const request = config as InternalAxiosRequestConfig;
      throw new AxiosError('refused', undefined, request, null, {
        status: 409, statusText: '', headers: {}, config: request, data: refusal,
      });
    };
    await expect(startRun('wf', 'yes', 't')).rejects.toMatchObject({
      message: refusal.detail, code: 'question_not_shown', question: { interrupt_id: 'i-open' },
    });
  });
});
