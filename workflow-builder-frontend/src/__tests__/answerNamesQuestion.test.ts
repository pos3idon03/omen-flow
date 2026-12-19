import { describe, it, expect, vi, afterEach } from 'vitest';
import { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import apiClient from '../api/client';
import { resumeAgentRun, startAgentRun } from '../api/agents';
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

  it('in the resume of an agent chat, and never in its start', async () => {
    const post = vi.spyOn(apiClient, 'post').mockResolvedValue({ data: {} });
    await resumeAgentRun('a', 't', 'rejected', 'No', 'i1');
    await startAgentRun('a', 'Hello', null, []);
    expect(post.mock.calls).toEqual([
      ['/agents/a/chat/t/resume', { decision: 'rejected', feedback: 'No', interrupt_id: 'i1' }],
      ['/agents/a/chat/start', { message: 'Hello', thread_id: null, attachments: [] }],
    ]);
  });

  it('and a refused request keeps the open question', async () => {
    apiClient.defaults.adapter = async (config) => {
      const request = config as InternalAxiosRequestConfig;
      throw new AxiosError('refused', undefined, request, null, {
        status: 409, statusText: '', headers: {}, config: request, data: refusal,
      });
    };
    const open = {
      message: refusal.detail, code: 'question_not_shown', question: { interrupt_id: 'i-open' },
    };
    await expect(startRun('wf', 'yes', 't')).rejects.toMatchObject(open);
    await expect(resumeAgentRun('a', 't', 'approved')).rejects.toMatchObject(open);
  });
});
