import { saveMessage, updateMessage } from '../history';
import apiClient from '../client';

vi.mock('../client', () => ({
  default: { post: vi.fn(), get: vi.fn(), patch: vi.fn() },
}));

const mockedPost = vi.mocked(apiClient.post);
const mockedPatch = vi.mocked(apiClient.patch);

describe('saveMessage', () => {
  afterEach(() => vi.resetAllMocks());

  it('sends message_type in POST body when provided', async () => {
    mockedPost.mockResolvedValue({
      data: {
        id: 'm1', chat_id: 'c1', query: 'hi', response: 'what time?',
        order_number: 1, workflow_name: null, message_type: 'clarifier',
        created_at: '2026-01-01T00:00:00Z',
      },
    });

    await saveMessage('c1', {
      query: 'hi',
      response: 'what time?',
      message_type: 'clarifier',
    });

    expect(mockedPost).toHaveBeenCalledWith(
      '/chat/conversations/c1/messages',
      { query: 'hi', response: 'what time?', message_type: 'clarifier' },
    );
  });

  it('omits message_type when not provided', async () => {
    mockedPost.mockResolvedValue({
      data: {
        id: 'm2', chat_id: 'c1', query: 'q', response: 'r',
        order_number: 1, workflow_name: null, message_type: 'exchange',
        created_at: '2026-01-01T00:00:00Z',
      },
    });

    await saveMessage('c1', { query: 'q', response: 'r' });

    expect(mockedPost).toHaveBeenCalledWith(
      '/chat/conversations/c1/messages',
      { query: 'q', response: 'r' },
    );
  });
});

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
