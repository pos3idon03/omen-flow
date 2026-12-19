import { vi } from 'vitest';
import { resumeAgentRun, startAgentRun } from '../api/agents';
import { followRun } from '../api/runs';
import type { AgentChatEvent } from '../types/agent';
import { answers } from './runAnswers';

// For tests that mock `api/agents` and `api/runs`.

type Send = (event: AgentChatEvent) => void;

/** The run of the latest message or answer to an agent. */
export const CHAT_RUN = 'run-chat';
let read: Send | null;
let waiting: AgentChatEvent[];
let take: () => void;
let refuse: (err: Error) => void;

/** An event of that run. With the first one the server has taken the request. */
export const chat: Send = (event) => {
  take();
  if (read) read(event);
  else waiting.push(event);
};

/** The request for it fails. */
export const chatFails = (err: Error) => refuse(err);

/** Answers the requests for a run. `other` follows the runs that go on after a reviewer. */
export function agentRuns(other: (onEvent: Send) => AbortController = () => new AbortController()) {
  const request = () => {
    [read, waiting] = [null, []];
    return new Promise<never>((resolve, reject) => {
      take = () => resolve({ ...answers.start.without_a_conversation, run_id: CHAT_RUN } as never);
      refuse = reject;
    });
  };
  vi.mocked(startAgentRun).mockImplementation(request);
  vi.mocked(resumeAgentRun).mockImplementation(request);
  vi.mocked(followRun).mockImplementation((id, onEvent) => {
    if (id !== CHAT_RUN) return other(onEvent as never);
    const controller = new AbortController();
    // Like the real one: nothing arrives once it is aborted.
    read = (event) => void (controller.signal.aborted || onEvent(event as never));
    waiting.splice(0).forEach(read);
    return controller;
  });
}
