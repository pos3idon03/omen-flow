import { useChatStore } from '../chatStore';
import type { Attachment } from '../../types/execution';
import type { Conversation } from '../../types/chat';

const mockPdfAttachment: Attachment = {
  file_url: 'https://storage.example.com/invoices/inv-001.pdf',
  file_type: 'pdf',
  mime_type: 'application/pdf',
  original_name: 'invoice.pdf',
  extracted_text: 'Invoice #001 — Total: $500',
};

const mockImageAttachment: Attachment = {
  file_url: 'https://storage.example.com/images/photo.png',
  file_type: 'image',
  mime_type: 'image/png',
  original_name: 'photo.png',
  image_url: 'https://storage.example.com/images/photo.png',
};

let capturedStartRunArgs: {
  workflowId: string;
  message: string;
  threadId?: string;
  attachments?: Attachment[];
} | null = null;

let capturedUploadOptions: Array<{ workflowId?: string }> = [];

vi.mock('../../api/chat', () => ({
  streamChatRoute: vi.fn(),
  uploadAttachment: vi.fn((_: File, options?: { workflowId?: string }) => {
    capturedUploadOptions.push(options ?? {});
    return Promise.resolve({
      status: 'ok',
      attachment: mockPdfAttachment,
    });
  }),
  terminateThread: vi.fn(),
  matchWorkflowRoute: vi.fn(),
  generateChatTitle: vi.fn().mockResolvedValue('Generated Title'),
}));

vi.mock('../../api/runs', () => ({
  startRun: vi.fn(
    (workflowId: string, message: string, threadId?: string, attachments?: Attachment[]) => {
      capturedStartRunArgs = { workflowId, message, threadId, attachments };
      return Promise.resolve({ run_id: 'run-test', thread_id: 'thread-test', status: 'queued' });
    },
  ),
  resumeRun: vi.fn(() => Promise.resolve({ run_id: 'run-r', thread_id: 'thread-r', status: 'queued' })),
  subscribeRunEvents: vi.fn(() => new AbortController()),
  terminateRun: vi.fn(),
  getRunStatus: vi.fn(),
}));

vi.mock('../../api/history', () => ({
  createConversation: vi.fn().mockResolvedValue({
    id: 'conv-new',
    title: 'New Chat',
    mode: 'auto',
    created_at: new Date().toISOString(),
  }),
  listConversations: vi.fn().mockResolvedValue([]),
  updateConversation: vi.fn().mockResolvedValue({}),
  deleteConversation: vi.fn().mockResolvedValue({}),
  fetchMessages: vi.fn().mockResolvedValue({ messages: [], has_more: false }),
  saveMessage: vi.fn().mockResolvedValue({}),
}));

function makeConversation(overrides: Partial<Conversation> = {}): Conversation {
  return {
    id: 'conv-1',
    title: 'Test Chat',
    mode: 'auto',
    messages: [],
    createdAt: new Date().toISOString(),
    ...overrides,
  };
}

describe('auto-routing attachment passthrough', () => {
  beforeEach(() => {
    capturedStartRunArgs = null;
    capturedUploadOptions = [];
    useChatStore.setState({
      conversations: [makeConversation()],
      activeConversationId: 'conv-1',
      mode: 'auto',
      selectedWorkflowId: null,
      selectedLlmConfigId: null,
      running: false,
      uploading: false,
      streamingContent: '',
      activeNodeName: null,
      controller: null,
      interruptPending: false,
      pendingRouteMatch: null,
    });
  });

  it('stores File[] in pendingRouteMatch and defers upload until confirmation', async () => {
    const { uploadAttachment, matchWorkflowRoute } = await import('../../api/chat');

    (matchWorkflowRoute as ReturnType<typeof vi.fn>).mockResolvedValue({
      matched_workflow: { id: 'wf-1', name: 'Invoice Processor', description: '' },
      alternatives: [],
    });

    const fakeFile = new File(['pdf-bytes'], 'invoice.pdf', { type: 'application/pdf' });
    await useChatStore.getState().sendMessage(
      'Invoice received',
      [fakeFile],
      { documentContext: 'Invoice with totals and due date' },
    );

    const pending = useChatStore.getState().pendingRouteMatch;
    expect(pending).not.toBeNull();
    expect(pending!.files).toBeDefined();
    expect(pending!.files).toHaveLength(1);
    expect(pending!.files![0]).toBeInstanceOf(File);
    expect(pending!.attachments).toBeUndefined();
    expect(uploadAttachment).not.toHaveBeenCalled();
  });

  it('confirmWorkflow uploads with workflow context and passes attachments to startRun', async () => {
    const fakeFile = new File(['pdf-bytes'], 'invoice.pdf', { type: 'application/pdf' });
    useChatStore.setState({
      pendingRouteMatch: {
        userMessage: 'Invoice received',
        matchedWorkflow: { id: 'wf-1', name: 'Invoice Processor', description: '' },
        alternatives: [],
        files: [fakeFile],
        rejected: false,
      },
    });

    useChatStore.getState().confirmWorkflow();
    await vi.waitFor(() => expect(capturedStartRunArgs).not.toBeNull());

    expect(capturedStartRunArgs!.workflowId).toBe('wf-1');
    expect(capturedStartRunArgs!.attachments).toEqual([mockPdfAttachment]);
    expect(capturedUploadOptions).toEqual([{ workflowId: 'wf-1' }]);
  });

  it('selectAlternative uploads with workflow context and passes attachments to startRun', async () => {
    const fakeFile = new File(['pdf-bytes'], 'invoice.pdf', { type: 'application/pdf' });
    useChatStore.setState({
      pendingRouteMatch: {
        userMessage: 'Invoice received',
        matchedWorkflow: { id: 'wf-1', name: 'Invoice Processor', description: '' },
        alternatives: [{ id: 'wf-2', name: 'Document Scanner', description: '' }],
        files: [fakeFile],
        rejected: false,
      },
    });

    useChatStore.getState().selectAlternative('wf-2');
    await vi.waitFor(() => expect(capturedStartRunArgs).not.toBeNull());

    expect(capturedStartRunArgs!.workflowId).toBe('wf-2');
    expect(capturedStartRunArgs!.attachments).toEqual([mockPdfAttachment]);
    expect(capturedUploadOptions).toEqual([{ workflowId: 'wf-2' }]);
  });

  it('confirmWorkflow without attachments passes undefined', async () => {
    useChatStore.setState({
      pendingRouteMatch: {
        userMessage: 'Hello',
        matchedWorkflow: { id: 'wf-1', name: 'Greeter', description: '' },
        alternatives: [],
        rejected: false,
      },
    });

    useChatStore.getState().confirmWorkflow();
    await vi.waitFor(() => expect(capturedStartRunArgs).not.toBeNull());

    expect(capturedStartRunArgs!.attachments).toBeUndefined();
  });
});
