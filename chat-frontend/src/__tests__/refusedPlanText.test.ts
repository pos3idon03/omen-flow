import { beforeEach, expect, it, vi } from 'vitest';
import { createDeepAgentConversation, streamDeepAgentPlan } from '../api/deepAgent';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { noteEnd, takeKept } from '../utils/signInEnd';

vi.mock('../api/deepAgent', () => ({
  createDeepAgentConversation: vi.fn(),
  saveDeepAgentMessage: vi.fn().mockResolvedValue({}),
  streamDeepAgentPlan: vi.fn(),
}));

const refusal = (status: number) => Object.assign(new Error('Refused'), { status });

beforeEach(() => {
  sessionStorage.clear();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
  vi.mocked(createDeepAgentConversation).mockResolvedValue({ id: 'c1' } as never);
});

/** Sends a request that the server refuses; then the sign-in ends. Returns what waits for the next one. */
async function refused() {
  await useDeepAgentStore.getState().sendMessage('Compare the offers');
  await vi.waitFor(() => expect(useDeepAgentStore.getState().planStatus).toBe('error'));
  noteEnd('ann');
  return takeKept();
}

it('a request is not lost when its conversation is refused because the sign-in has ended', async () => {
  vi.mocked(createDeepAgentConversation).mockRejectedValue(refusal(401));
  expect(await refused()).toBe('Compare the offers');
});

it.each([[401, 'Compare the offers'], [500, '']])('a request whose plan is refused with %s leaves "%s"', async (status, text) => {
  vi.mocked(streamDeepAgentPlan).mockImplementation((_intent, _history, _onEvent, onError) => {
    setTimeout(() => onError(refusal(status)));
    return new AbortController();
  });
  expect(await refused()).toBe(text);
});
