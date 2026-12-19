import { updateMessage } from '../history';
import apiClient from '../client';

vi.mock('../client', () => ({
  default: { patch: vi.fn() },
}));

const mockedPatch = vi.mocked(apiClient.patch);

describe('updateMessage', () => {
  afterEach(() => vi.resetAllMocks());

  it('sends PATCH to the correct URL with body', async () => {
    mockedPatch.mockResolvedValue({
      data: {
        id: 'm1', chat_id: 'c1', query: 'hello', response: 'result',
        order_number: 1, workflow_name: 'Agent', message_type: 'exchange',
        created_at: '2026-01-01T00:00:00Z',
      },
    });

    await updateMessage('c1', 'm1', {
      response: 'result',
      message_type: 'exchange',
      workflow_name: 'Agent',
    });

    expect(mockedPatch).toHaveBeenCalledWith(
      '/chat/conversations/c1/messages/m1',
      { response: 'result', message_type: 'exchange', workflow_name: 'Agent' },
    );
  });

  it('sends partial update with only response', async () => {
    mockedPatch.mockResolvedValue({
      data: {
        id: 'm2', chat_id: 'c1', query: 'q', response: 'new-r',
        order_number: 1, workflow_name: null, message_type: 'exchange',
        created_at: '2026-01-01T00:00:00Z',
      },
    });

    await updateMessage('c1', 'm2', { response: 'new-r' });

    expect(mockedPatch).toHaveBeenCalledWith(
      '/chat/conversations/c1/messages/m2',
      { response: 'new-r' },
    );
  });
});
