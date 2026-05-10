import { toMessages } from '../chatStore';
import type { MessageRecord } from '../../api/history';

describe('toMessages', () => {
  it('converts exchange records to user + assistant pairs', () => {
    const records: MessageRecord[] = [
      {
        id: 'r1', chat_id: 'c1', query: 'hello', response: 'hi there',
        order_number: 1, workflow_name: 'TaskAgent', message_type: 'exchange',
        created_at: '2026-01-01T00:00:00Z',
      },
    ];

    const msgs = toMessages(records);

    expect(msgs).toHaveLength(2);
    expect(msgs[0]).toMatchObject({ role: 'user', content: 'hello' });
    expect(msgs[1]).toMatchObject({ role: 'assistant', content: 'hi there', workflowName: 'TaskAgent' });
  });

  it('converts clarifier records to user + interrupt pairs', () => {
    const records: MessageRecord[] = [
      {
        id: 'r2', chat_id: 'c1', query: 'add event', response: 'What time?',
        order_number: 1, workflow_name: null, message_type: 'clarifier',
        created_at: '2026-01-01T00:00:00Z',
      },
    ];

    const msgs = toMessages(records);

    expect(msgs).toHaveLength(2);
    expect(msgs[0]).toMatchObject({ role: 'user', content: 'add event' });
    expect(msgs[1]).toMatchObject({ role: 'interrupt', content: 'What time?' });
  });

  it('handles mixed exchange and clarifier records in order', () => {
    const records: MessageRecord[] = [
      {
        id: 'r1', chat_id: 'c1', query: 'create event', response: 'What time?',
        order_number: 1, workflow_name: null, message_type: 'clarifier',
        created_at: '2026-01-01T00:00:00Z',
      },
      {
        id: 'r2', chat_id: 'c1', query: '9pm', response: 'How long?',
        order_number: 2, workflow_name: null, message_type: 'clarifier',
        created_at: '2026-01-01T00:01:00Z',
      },
      {
        id: 'r3', chat_id: 'c1', query: '2 hours', response: 'Event created!',
        order_number: 3, workflow_name: 'Calendar', message_type: 'exchange',
        created_at: '2026-01-01T00:02:00Z',
      },
    ];

    const msgs = toMessages(records);

    expect(msgs).toHaveLength(6);
    expect(msgs[0]).toMatchObject({ role: 'user', content: 'create event' });
    expect(msgs[1]).toMatchObject({ role: 'interrupt', content: 'What time?' });
    expect(msgs[2]).toMatchObject({ role: 'user', content: '9pm' });
    expect(msgs[3]).toMatchObject({ role: 'interrupt', content: 'How long?' });
    expect(msgs[4]).toMatchObject({ role: 'user', content: '2 hours' });
    expect(msgs[5]).toMatchObject({ role: 'assistant', content: 'Event created!', workflowName: 'Calendar' });
  });

  it('returns empty array for empty records', () => {
    expect(toMessages([])).toEqual([]);
  });

  it('restores interrupt metadata and query attachments from metadata', () => {
    const records: MessageRecord[] = [
      {
        id: 'r-meta',
        chat_id: 'c1',
        query: 'post this',
        response: 'Approval needed',
        order_number: 1,
        workflow_name: null,
        message_type: 'clarifier',
        metadata: {
          interrupt_node: 'Telegram Reporter',
          interrupt_content: 'Image + caption draft',
          interrupt_type: 'input',
          notification_channel: 'approvals_page',
          query_attachments: [
            {
              file_url: 'https://cdn.example.com/a.png',
              file_type: 'image',
              mime_type: 'image/png',
              original_name: 'a.png',
            },
          ],
        },
        created_at: '2026-01-01T00:00:00Z',
      },
    ];

    const msgs = toMessages(records);

    expect(msgs[0]).toMatchObject({
      role: 'user',
      attachments: [{ original_name: 'a.png' }],
    });
    expect(msgs[1]).toMatchObject({
      role: 'interrupt',
      interruptNode: 'Telegram Reporter',
      interruptContent: 'Image + caption draft',
      interruptType: 'input',
      notificationChannel: 'approvals_page',
    });
  });

  it('produces only the user bubble for pending messages', () => {
    const records: MessageRecord[] = [
      {
        id: 'r-pending', chat_id: 'c1', query: 'run analysis', response: '',
        order_number: 1, workflow_name: null, message_type: 'pending',
        created_at: '2026-01-01T00:00:00Z',
      },
    ];

    const msgs = toMessages(records);

    expect(msgs).toHaveLength(1);
    expect(msgs[0]).toMatchObject({ role: 'user', content: 'run analysis' });
  });

  it('handles pending followed by completed messages', () => {
    const records: MessageRecord[] = [
      {
        id: 'r-prev', chat_id: 'c1', query: 'hello', response: 'hi there',
        order_number: 1, workflow_name: null, message_type: 'exchange',
        created_at: '2026-01-01T00:00:00Z',
      },
      {
        id: 'r-pending', chat_id: 'c1', query: 'run analysis', response: '',
        order_number: 2, workflow_name: null, message_type: 'pending',
        created_at: '2026-01-01T00:01:00Z',
      },
    ];

    const msgs = toMessages(records);

    expect(msgs).toHaveLength(3);
    expect(msgs[0]).toMatchObject({ role: 'user', content: 'hello' });
    expect(msgs[1]).toMatchObject({ role: 'assistant', content: 'hi there' });
    expect(msgs[2]).toMatchObject({ role: 'user', content: 'run analysis' });
  });

  it('treats records without message_type as assistant (backward compat)', () => {
    const records = [
      {
        id: 'r1', chat_id: 'c1', query: 'q', response: 'r',
        order_number: 1, workflow_name: null, message_type: 'exchange',
        created_at: '2026-01-01T00:00:00Z',
      },
    ] satisfies MessageRecord[];

    const msgs = toMessages(records);
    expect(msgs[1]).toMatchObject({ role: 'assistant' });
  });
});
