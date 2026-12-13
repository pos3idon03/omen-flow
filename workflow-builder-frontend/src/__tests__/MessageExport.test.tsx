import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import MessageExportMenu from '../components/shared/MessageExportMenu';
import { useUIStore } from '../stores/uiStore';

const mockExportMessage = vi.fn();

vi.mock('../api/export', () => ({
  exportMessage: (...args: unknown[]) => mockExportMessage(...args),
}));

describe('MessageExportMenu', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockExportMessage.mockResolvedValue({
      signed_url: 'https://storage.example.com/file.docx',
      filename: 'export.docx',
    });
  });

  it('does not render when markdown is empty', () => {
    const { container } = render(<MessageExportMenu markdown="   " />);
    expect(container.firstChild).toBeNull();
  });

  it('renders export button for non-empty markdown', () => {
    render(<MessageExportMenu markdown="# Hello" />);
    expect(screen.getByTitle('Export message')).toBeInTheDocument();
  });

  it('opens dropdown on click', async () => {
    const user = userEvent.setup();
    render(<MessageExportMenu markdown="# Hello" />);

    await user.click(screen.getByTitle('Export message'));

    expect(screen.getByText('Word')).toBeInTheDocument();
    expect(screen.getByText('PDF')).toBeInTheDocument();
    expect(screen.getByText('HTML')).toBeInTheDocument();
    expect(screen.getByText('PowerPoint')).toBeInTheDocument();
  });

  it('calls exportMessage with correct format on click', async () => {
    const user = userEvent.setup();
    const windowSpy = vi.spyOn(window, 'open').mockImplementation(() => null);

    render(<MessageExportMenu markdown="# Report" />);

    await user.click(screen.getByTitle('Export message'));
    await user.click(screen.getByText('Word'));

    await waitFor(() => {
      expect(mockExportMessage).toHaveBeenCalledWith({
        markdown: '# Report',
        format: 'docx',
      });
    });

    expect(windowSpy).toHaveBeenCalledWith(
      'https://storage.example.com/file.docx',
      '_blank',
      'noopener,noreferrer',
    );

    windowSpy.mockRestore();
  });

  it('calls exportMessage with pdf format', async () => {
    const user = userEvent.setup();
    vi.spyOn(window, 'open').mockImplementation(() => null);

    render(<MessageExportMenu markdown="# Test" />);
    await user.click(screen.getByTitle('Export message'));
    await user.click(screen.getByText('PDF'));

    await waitFor(() => {
      expect(mockExportMessage).toHaveBeenCalledWith({
        markdown: '# Test',
        format: 'pdf',
      });
    });
  });

  it('closes dropdown after export completes', async () => {
    const user = userEvent.setup();
    vi.spyOn(window, 'open').mockImplementation(() => null);

    render(<MessageExportMenu markdown="# Test" />);
    await user.click(screen.getByTitle('Export message'));

    expect(screen.getByText('Word')).toBeInTheDocument();

    await user.click(screen.getByText('HTML'));

    await waitFor(() => {
      expect(screen.queryByText('Word')).not.toBeInTheDocument();
    });
  });

  it('says why a message could not be exported', async () => {
    const user = userEvent.setup();
    useUIStore.setState({ toasts: [] });
    mockExportMessage.mockRejectedValue(new Error('The file storage is full.'));

    render(<MessageExportMenu markdown="# Test" />);
    await user.click(screen.getByTitle('Export message'));
    await user.click(screen.getByText('PDF'));

    await waitFor(() => {
      expect(useUIStore.getState().toasts).toMatchObject([{ message: 'The file storage is full.', type: 'error' }]);
    });
  });
});
