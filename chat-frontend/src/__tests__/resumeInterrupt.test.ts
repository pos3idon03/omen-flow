import { describe, it, expect, vi, beforeEach } from 'vitest';
import { matchWorkflowRoute } from '../api/chat';

vi.mock('../api/client', () => {
  const mockPost = vi.fn();
  return {
    default: { post: mockPost, get: vi.fn() },
    getAuthHeaders: () => ({ 'Content-Type': 'application/json' }),
  };
});

describe('matchWorkflowRoute conversation_history', () => {
  let mockPost: ReturnType<typeof vi.fn>;

  beforeEach(async () => {
    const client = await import('../api/client');
    mockPost = client.default.post as ReturnType<typeof vi.fn>;
    mockPost.mockReset();
    mockPost.mockResolvedValue({
      data: {
        matched_workflow: { id: 'wf-1', name: 'Test', description: '' },
        alternatives: [],
      },
    });
  });

  it('sends conversation_history when provided', async () => {
    const history = [
      { role: 'user', content: 'First message' },
      { role: 'assistant', content: 'First reply' },
    ];

    await matchWorkflowRoute('Follow up', undefined, {
      conversationHistory: history,
    });

    expect(mockPost).toHaveBeenCalledWith(
      '/chat/route/match',
      expect.objectContaining({
        conversation_history: history,
      }),
    );
  });

  it('does not send conversation_history when not provided', async () => {
    await matchWorkflowRoute('Simple query');

    expect(mockPost).toHaveBeenCalledWith(
      '/chat/route/match',
      expect.objectContaining({
        conversation_history: undefined,
      }),
    );
  });

  it('sends conversation_history with routing_context', async () => {
    const history = [{ role: 'user', content: 'prev' }];

    await matchWorkflowRoute('retry', undefined, {
      conversationHistory: history,
      routingContext: {
        prior_suggested_workflow_id: 'wf-old',
        prior_suggested_workflow_name: 'Old WF',
        clarification_notes: 'try different',
      },
    });

    const body = mockPost.mock.calls[0][1];
    expect(body.conversation_history).toEqual(history);
    expect(body.routing_context.prior_suggested_workflow_id).toBe('wf-old');
  });
});
