import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import userEvent from '@testing-library/user-event';
import ToolsPage from '../pages/ToolsPage';
import { useToolStore } from '../stores/toolStore';
import type { ToolResponse } from '../types/tool';

const mockRunToolPlayground = vi.fn().mockResolvedValue({
  plan: '',
  thinking: '',
  steps: [],
  final_answer: 'Done',
  success: true,
  error: null,
});

const mockUploadAttachment = vi.fn().mockResolvedValue({
  status: 'ok',
  attachment: {
    file_url: 'https://example.com/test.pdf',
    file_type: 'pdf',
    mime_type: 'application/pdf',
    original_name: 'test.pdf',
    shared_filename: 'tmp_test.pdf',
  },
});

vi.mock('../api/tools', () => ({
  nangoAuthStart: vi.fn(),
  nangoSaveConnection: vi.fn(),
  nangoAuthStatus: vi.fn().mockResolvedValue([]),
  nangoAuthDisconnect: vi.fn(),
  runToolPlayground: (...args: unknown[]) => mockRunToolPlayground(...args),
}));

vi.mock('../api/execution', () => ({
  uploadAttachment: (...args: unknown[]) => mockUploadAttachment(...args),
}));

const makeTool = (overrides: Partial<ToolResponse> = {}): ToolResponse => ({
  id: 'tool-1',
  name: 'nango_gmail_toolkit',
  description: 'Gmail',
  instructions: '',
  source_tool: 'nango_gmail_toolkit',
  url: '',
  transport: 'http',
  has_api_key: true,
  tool_type: 'mcp',
  is_builtin: true,
  auth_method: 'api_key_query',
  ...overrides,
});

describe('ToolPlaygroundModal – attachments', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useToolStore.setState({
      tools: [makeTool()],
      loading: false,
    });
  });

  function renderPage() {
    return render(
      <MemoryRouter>
        <ToolsPage />
      </MemoryRouter>,
    );
  }

  async function openPlayground() {
    renderPage();
    const playgroundBtn = screen.getAllByTitle('Playground')[0];
    await userEvent.click(playgroundBtn);
    await waitFor(() => {
      expect(screen.getByText(/Playground —/)).toBeInTheDocument();
    });
  }

  it('shows an Attach button in the playground modal', async () => {
    await openPlayground();
    expect(screen.getByText('Attach')).toBeInTheDocument();
  });

  it('uploads a file and shows an attachment chip', async () => {
    await openPlayground();

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    expect(fileInput).toBeTruthy();

    const file = new File(['test content'], 'test.pdf', { type: 'application/pdf' });
    await userEvent.upload(fileInput, file);

    await waitFor(() => {
      expect(mockUploadAttachment).toHaveBeenCalledWith(file, { pdfOcrMode: 'markitdown' });
    });

    await waitFor(() => {
      expect(screen.getByText(/PDF.*test\.pdf/)).toBeInTheDocument();
    });
  });

  it('removes an attachment chip when clicking X', async () => {
    await openPlayground();

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File(['test content'], 'test.pdf', { type: 'application/pdf' });
    await userEvent.upload(fileInput, file);

    await waitFor(() => {
      expect(screen.getByText(/PDF.*test\.pdf/)).toBeInTheDocument();
    });

    const removeBtn = screen.getByText(/PDF.*test\.pdf/).closest('span')?.querySelector('button');
    expect(removeBtn).toBeTruthy();
    await userEvent.click(removeBtn!);

    await waitFor(() => {
      expect(screen.queryByText(/PDF.*test\.pdf/)).not.toBeInTheDocument();
    });
  });

  it('sends attachments when running the playground', async () => {
    await openPlayground();

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File(['test content'], 'test.pdf', { type: 'application/pdf' });
    await userEvent.upload(fileInput, file);

    await waitFor(() => {
      expect(screen.getByText(/PDF.*test\.pdf/)).toBeInTheDocument();
    });

    const promptInput = screen.getByPlaceholderText(/Describe what you want to test/);
    await userEvent.type(promptInput, 'Summarise this document');

    const runButton = screen.getByRole('button', { name: /Run/ });
    await userEvent.click(runButton);

    await waitFor(() => {
      expect(mockRunToolPlayground).toHaveBeenCalledWith(
        'tool-1',
        'Summarise this document',
        expect.arrayContaining([
          expect.objectContaining({
            file_type: 'pdf',
            original_name: 'test.pdf',
            shared_filename: 'tmp_test.pdf',
          }),
        ]),
      );
    });
  });

  it('sends undefined attachments when none are added', async () => {
    await openPlayground();

    const promptInput = screen.getByPlaceholderText(/Describe what you want to test/);
    await userEvent.type(promptInput, 'Just a text query');

    const runButton = screen.getByRole('button', { name: /Run/ });
    await userEvent.click(runButton);

    await waitFor(() => {
      expect(mockRunToolPlayground).toHaveBeenCalledWith(
        'tool-1',
        'Just a text query',
        undefined,
      );
    });
  });
});
