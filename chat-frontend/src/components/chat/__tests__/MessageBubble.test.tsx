import { render, screen } from '@testing-library/react';
import MessageBubble from '../MessageBubble';
import type { ChatMessage } from '../../../types/chat';

describe('MessageBubble', () => {
  it('renders plain text for user messages', () => {
    const msg: ChatMessage = {
      id: 'u1',
      role: 'user',
      content: 'Hello world',
      timestamp: '2026-01-01T00:00:00Z',
    };

    render(<MessageBubble message={msg} />);
    expect(screen.getByText('Hello world')).toBeInTheDocument();
  });

  it('renders markdown for assistant messages', () => {
    const msg: ChatMessage = {
      id: 'a1',
      role: 'assistant',
      content: '**bold text** and [a link](https://example.com)',
      timestamp: '2026-01-01T00:00:00Z',
    };

    render(<MessageBubble message={msg} />);
    expect(screen.getByText('bold text')).toBeInTheDocument();
    expect(screen.getByText('a link')).toHaveAttribute('href', 'https://example.com');
  });

  it('renders markdown for interrupt messages', () => {
    const msg: ChatMessage = {
      id: 'i1',
      role: 'interrupt',
      content: '### Review\n\nPlease review the **proposal**.',
      timestamp: '2026-01-01T00:00:00Z',
      interruptNode: 'Proposal Approver',
    };

    render(<MessageBubble message={msg} />);
    expect(screen.getByText('Review')).toBeInTheDocument();
    expect(screen.getByText('proposal')).toBeInTheDocument();
    expect(screen.getByText('Proposal Approver')).toBeInTheDocument();
  });

  it('renders interruptContent in a separate review section', () => {
    const msg: ChatMessage = {
      id: 'i2',
      role: 'interrupt',
      content: 'Review the proposal',
      interruptContent: '### Executive Summary\n\nBuy **laptops** for the team.',
      interruptNode: 'Proposal Approver',
      timestamp: '2026-01-01T00:00:00Z',
    };

    render(<MessageBubble message={msg} />);
    expect(screen.getByText('Content for review')).toBeInTheDocument();
    expect(screen.getByText('Executive Summary')).toBeInTheDocument();
    expect(screen.getByText('laptops')).toBeInTheDocument();
  });

  it('does not render review section when interruptContent is absent', () => {
    const msg: ChatMessage = {
      id: 'i3',
      role: 'interrupt',
      content: 'What is your email?',
      interruptNode: 'Clarifier',
      timestamp: '2026-01-01T00:00:00Z',
    };

    render(<MessageBubble message={msg} />);
    expect(screen.queryByText('Content for review')).not.toBeInTheDocument();
  });

  it('shows workflow name for assistant messages', () => {
    const msg: ChatMessage = {
      id: 'a2',
      role: 'assistant',
      content: 'Done!',
      timestamp: '2026-01-01T00:00:00Z',
      workflowName: 'Purchase Workflow',
    };

    render(<MessageBubble message={msg} />);
    expect(screen.getByText('via Purchase Workflow')).toBeInTheDocument();
  });

  it('renders attachment chips when user message text is empty', () => {
    const msg: ChatMessage = {
      id: 'u-empty',
      role: 'user',
      content: '',
      timestamp: '2026-01-01T00:00:00Z',
      attachments: [
        {
          file_url: '',
          file_type: 'pdf',
          mime_type: 'application/pdf',
          original_name: 'only-file.pdf',
        },
      ],
    };

    render(<MessageBubble message={msg} />);
    expect(screen.getByText('only-file.pdf')).toBeInTheDocument();
  });

  it('renders attachment chips on user message bubble', () => {
    const msg: ChatMessage = {
      id: 'u2',
      role: 'user',
      content: 'Here is my file',
      timestamp: '2026-01-01T00:00:00Z',
      attachments: [
        {
          file_url: 'https://storage.example.com/invoice.pdf',
          file_type: 'pdf',
          mime_type: 'application/pdf',
          original_name: 'invoice.pdf',
        },
      ],
    };

    render(<MessageBubble message={msg} />);
    expect(screen.getByText('invoice.pdf')).toBeInTheDocument();
    expect(screen.getByText('Here is my file')).toBeInTheDocument();
  });

  it('shows count label when multiple attachments are present', () => {
    const msg: ChatMessage = {
      id: 'u3',
      role: 'user',
      content: 'See attached',
      timestamp: '2026-01-01T00:00:00Z',
      attachments: [
        { file_url: '', file_type: 'pdf', mime_type: 'application/pdf', original_name: 'a.pdf' },
        { file_url: '', file_type: 'excel', mime_type: 'application/vnd.ms-excel', original_name: 'b.xlsx' },
        { file_url: '', file_type: 'image', mime_type: 'image/png', original_name: 'c.png' },
      ],
    };

    render(<MessageBubble message={msg} />);
    expect(screen.getByText('3 files attached')).toBeInTheDocument();
  });

  it('truncates long attachment names to 20 chars', () => {
    const msg: ChatMessage = {
      id: 'u4',
      role: 'user',
      content: 'Check this',
      timestamp: '2026-01-01T00:00:00Z',
      attachments: [
        {
          file_url: '',
          file_type: 'pdf',
          mime_type: 'application/pdf',
          original_name: 'quarterly_financial_report_2026.pdf',
        },
      ],
    };

    render(<MessageBubble message={msg} />);
    expect(screen.getByText('quarterly_financial_...')).toBeInTheDocument();
    expect(screen.queryByText('quarterly_financial_report_2026.pdf')).not.toBeInTheDocument();
  });

  it('does not render attachments for assistant messages', () => {
    const msg: ChatMessage = {
      id: 'a3',
      role: 'assistant',
      content: 'Response',
      timestamp: '2026-01-01T00:00:00Z',
      attachments: [
        { file_url: '', file_type: 'pdf', mime_type: 'application/pdf', original_name: 'file.pdf' },
      ],
    };

    render(<MessageBubble message={msg} />);
    expect(screen.queryByText('file.pdf')).not.toBeInTheDocument();
  });
});
