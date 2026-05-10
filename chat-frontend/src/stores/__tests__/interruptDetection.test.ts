import { useChatStore, toMessages } from '../chatStore';
import type { Conversation, ChatMessage } from '../../types/chat';
import type { MessageRecord } from '../../api/history';

function makeMsg(role: ChatMessage['role'], content = 'msg'): ChatMessage {
  return {
    id: `msg-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    role,
    content,
    timestamp: new Date().toISOString(),
  };
}

function makeConversation(
  overrides: Partial<Conversation> = {},
): Conversation {
  return {
    id: 'conv-1',
    title: 'Test',
    mode: 'manual',
    messages: [],
    createdAt: new Date().toISOString(),
    ...overrides,
  };
}

describe('interrupt detection from conversation messages', () => {
  beforeEach(() => {
    useChatStore.setState({
      conversations: [],
      activeConversationId: null,
      interruptPending: false,
      running: false,
    });
  });

  it('detects interrupt when last message is interrupt role', () => {
    const conv = makeConversation({
      messages: [
        makeMsg('user', 'hello'),
        makeMsg('interrupt', 'Please clarify'),
      ],
    });

    useChatStore.setState({
      conversations: [conv],
      activeConversationId: conv.id,
    });

    const state = useChatStore.getState();
    const active = state.getActiveConversation();
    expect(active).toBeDefined();
    const lastMsg = active!.messages[active!.messages.length - 1];
    expect(lastMsg.role).toBe('interrupt');
  });

  it('does not detect interrupt when last message is assistant', () => {
    const conv = makeConversation({
      messages: [
        makeMsg('user', 'hello'),
        makeMsg('interrupt', 'clarify?'),
        makeMsg('user', 'answer'),
        makeMsg('assistant', 'done'),
      ],
    });

    useChatStore.setState({
      conversations: [conv],
      activeConversationId: conv.id,
    });

    const state = useChatStore.getState();
    const active = state.getActiveConversation();
    const lastMsg = active!.messages[active!.messages.length - 1];
    expect(lastMsg.role).toBe('assistant');
  });

  it('handles empty messages (no interrupt)', () => {
    const conv = makeConversation({ messages: [] });

    useChatStore.setState({
      conversations: [conv],
      activeConversationId: conv.id,
    });

    const state = useChatStore.getState();
    const active = state.getActiveConversation();
    expect(active!.messages.length).toBe(0);
  });
});

describe('interruptWorkflowId on Conversation', () => {
  it('stores interruptWorkflowId on the conversation object', () => {
    const conv = makeConversation({
      interruptWorkflowId: 'wf-123',
      workflowId: 'wf-456',
    });

    expect(conv.interruptWorkflowId).toBe('wf-123');
    expect(conv.workflowId).toBe('wf-456');
  });

  it('falls back to workflowId when interruptWorkflowId is undefined', () => {
    const conv = makeConversation({
      workflowId: 'wf-456',
    });

    const wfId = conv.interruptWorkflowId || conv.workflowId;
    expect(wfId).toBe('wf-456');
  });
});

describe('toMessages preserves interrupt role for history reload', () => {
  it('marks clarifier records as interrupt role', () => {
    const records: MessageRecord[] = [
      {
        id: 'r1',
        chat_id: 'c1',
        query: 'buy presents',
        response: 'Please clarify the type',
        order_number: 1,
        workflow_name: null,
        message_type: 'clarifier',
        created_at: '2026-01-01T00:00:00Z',
      },
    ];

    const msgs = toMessages(records);
    expect(msgs).toHaveLength(2);
    expect(msgs[1].role).toBe('interrupt');
  });

  it('last message being interrupt is detectable after history load', () => {
    const records: MessageRecord[] = [
      {
        id: 'r1',
        chat_id: 'c1',
        query: 'buy presents',
        response: 'What type?',
        order_number: 1,
        workflow_name: null,
        message_type: 'clarifier',
        created_at: '2026-01-01T00:00:00Z',
      },
    ];

    const msgs = toMessages(records);
    const lastMsg = msgs[msgs.length - 1];
    expect(lastMsg.role).toBe('interrupt');
  });
});
