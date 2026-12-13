import { toMessages } from '../chatStore';
import { openQuestionIn } from '../runTurn';
import type { ChatMessage } from '../../types/chat';
import type { MessageRecord } from '../../api/history';

const message = (role: ChatMessage['role'], over: Partial<ChatMessage> = {}): ChatMessage =>
  ({ id: role, role, content: 'x', timestamp: '2026-01-01T00:00:00Z', ...over });
const record = (over: Partial<MessageRecord> = {}): MessageRecord => ({
  id: 'r1', chat_id: 'c1', query: 'buy presents', response: 'What type?', order_number: 1, workflow_name: null,
  message_type: 'clarifier', created_at: '2026-01-01T00:00:00Z', ...over,
});

describe('the open question of a conversation', () => {
  it('is its last message, when that is a question', () => {
    const question = message('interrupt');
    expect(openQuestionIn([message('user'), question])).toBe(question);
  });

  it.each([
    ['nothing was said', []],
    ['it was answered', [message('interrupt'), message('user')]],
    ['it was closed', [message('user'), message('interrupt', { closedReason: 'You left this question.' })]],
  ])('is none when %s', (_why, messages) => {
    expect(openQuestionIn(messages)).toBeNull();
  });

  it('is there again after a reload, and a closed one is not', () => {
    expect(openQuestionIn(toMessages([record()]))?.content).toBe('What type?');
    expect(openQuestionIn(toMessages([record({ metadata: { closed_reason: 'It was stopped.' } })]))).toBeNull();
  });
});
