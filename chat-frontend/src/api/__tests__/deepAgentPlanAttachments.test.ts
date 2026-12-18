import { describe, expect, it, vi } from 'vitest';
import { streamDeepAgentPlan } from '../deepAgent';
import { streamPost } from '../sse';

vi.mock('../sse', () => ({ streamPost: vi.fn(), followEvents: vi.fn() }));
vi.mock('../client', () => ({ default: {} }));

const FILE = { file_url: 'u', file_type: 'pdf' as const, mime_type: 'application/pdf', original_name: 'doc.pdf', storage_path: 'p' };
const body = () => vi.mocked(streamPost).mock.calls.at(-1)![1] as Record<string, unknown>;
const noop = () => {};

describe('streamDeepAgentPlan', () => {
  it('sends the files of the message with the plan request', () => {
    streamDeepAgentPlan('Sum it up', [], noop, noop, noop, { conversationId: 'c1', attachments: [FILE] });
    expect(body().attachments).toEqual([FILE]);
  });

  it('leaves them out when there are none', () => {
    streamDeepAgentPlan('Hi', [], noop, noop, noop, { conversationId: 'c1', attachments: [] });
    expect(body()).not.toHaveProperty('attachments');
  });
});
