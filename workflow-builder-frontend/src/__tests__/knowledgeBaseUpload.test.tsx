import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import DataIngestionTab from '../components/rag/DataIngestionTab';
import { uploadDocument } from '../api/rag';
import { useAuthStore } from '../stores/authStore';

vi.mock('../api/rag', () => ({ uploadDocument: vi.fn(), deleteDocument: vi.fn() }));

describe('the upload area of a knowledge base', () => {
  beforeEach(() => {
    vi.mocked(uploadDocument).mockReset();
    useAuthStore.setState({ user: { id: 'u1', platform_role: 'Builder' } as never });
    render(<DataIngestionTab store={{ id: 'kb', documents: [] } as never} onRefresh={vi.fn()} />);
  });

  it('is reached with Tab, and says what it is and what it takes', async () => {
    await userEvent.tab();
    const field = screen.getByLabelText(/Drop files here or browse.*Supported: PDF/);
    expect(field).toHaveFocus();
    expect(field).toHaveAttribute('type', 'file');
    // A field that is not displayed gets no focus in a browser.
    expect(field).not.toHaveClass('hidden');
  });

  it('says that it works, and takes the same file again after an error', async () => {
    let refuse = (_: Error) => {};
    vi.mocked(uploadDocument).mockReturnValue(new Promise((_, reject) => { refuse = reject; }) as never);
    const field = screen.getByLabelText(/Drop files here/) as HTMLInputElement;
    await userEvent.upload(field, new File(['x'], 'a.pdf', { type: 'application/pdf' }));
    expect(uploadDocument).toHaveBeenCalledWith('kb', expect.objectContaining({ name: 'a.pdf' }));
    expect(screen.getByRole('status')).toHaveTextContent('The files are being uploaded.');
    refuse(new Error('No space'));
    await waitFor(() => expect(screen.getByRole('status')).toBeEmptyDOMElement());
    expect(field.files).toHaveLength(0);
  });
});
