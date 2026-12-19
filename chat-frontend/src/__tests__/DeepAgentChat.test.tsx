import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import type { ActiveStep, DeepAgentChatMessage } from '../stores/deepAgentStore';
import type { DeepAgentPlan } from '../api/deepAgent';

const mockSendMessage = vi.fn();
const mockReset = vi.fn();
const mockApprovePlan = vi.fn();
const mockRejectPlan = vi.fn();

let mockMessages: DeepAgentChatMessage[] = [];
let mockPlanStatus = 'idle';
let mockRunning = false;
let mockStreamingContent = '';
let mockActiveStep: ActiveStep | null = null;
let mockError: string | null = null;
let mockCurrentPlan: DeepAgentPlan | null = null;

vi.mock('../stores/deepAgentStore', () => ({
  useDeepAgentStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      messages: mockMessages,
      planStatus: mockPlanStatus,
      running: mockRunning,
      streamingContent: mockStreamingContent,
      activeStep: mockActiveStep,
      error: mockError,
      currentPlan: mockCurrentPlan,
      sendMessage: mockSendMessage,
      reset: mockReset,
      approvePlan: mockApprovePlan,
      rejectPlan: mockRejectPlan,
    }),
}));

describe('DeepAgentChat', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockMessages = [];
    mockPlanStatus = 'idle';
    mockRunning = false;
    mockStreamingContent = '';
    mockActiveStep = null;
    mockError = null;
    mockCurrentPlan = null;
  });

  it('renders the Complex tasks header', () => {
    render(<DeepAgentChat />);
    expect(screen.getByText('Complex tasks')).toBeInTheDocument();
  });

  it('renders the New button', () => {
    render(<DeepAgentChat />);
    expect(screen.getByText('New')).toBeInTheDocument();
  });

  it('calls reset when New is clicked', () => {
    render(<DeepAgentChat />);
    fireEvent.click(screen.getByText('New'));
    expect(mockReset).toHaveBeenCalled();
  });

  it('renders user messages', () => {
    mockMessages = [
      {
        id: '1',
        role: 'user',
        content: 'Find competitor info',
        messageType: 'message',
        timestamp: new Date().toISOString(),
      },
    ];
    render(<DeepAgentChat />);
    expect(screen.getByText('Find competitor info')).toBeInTheDocument();
  });

  it('renders assistant messages', () => {
    mockMessages = [
      {
        id: '2',
        role: 'assistant',
        content: 'Here are the results',
        messageType: 'message',
        timestamp: new Date().toISOString(),
      },
    ];
    render(<DeepAgentChat />);
    expect(screen.getByText('Here are the results')).toBeInTheDocument();
  });

  it('renders a plan card for plan messages', () => {
    const plan: DeepAgentPlan = {
      reasoning: 'Test reasoning',
      steps: [
        {
          step_number: 1,
          agent_id: 'a1',
          agent_name: 'Test Agent',
          description: 'Do something',
          expected_input: '',
        },
      ],
    };
    mockMessages = [
      {
        id: '3',
        role: 'assistant',
        content: 'Plan ready',
        messageType: 'plan',
        plan,
        timestamp: new Date().toISOString(),
      },
    ];
    mockPlanStatus = 'awaiting_approval';
    mockCurrentPlan = plan;

    render(<DeepAgentChat />);
    expect(screen.getByText('Execution Plan')).toBeInTheDocument();
    expect(screen.getByText('Test Agent')).toBeInTheDocument();
    expect(screen.getByText('Do something')).toBeInTheDocument();
  });

  it('shows planning spinner', () => {
    mockPlanStatus = 'planning';
    render(<DeepAgentChat />);
    expect(screen.getByText(/Analyzing your request/)).toBeInTheDocument();
  });

  it('shows step progress indicator during execution', () => {
    mockPlanStatus = 'executing';
    mockActiveStep = { step: 2, agentName: 'Writer', description: '', label: 'Thinking', startedAt: null };
    render(<DeepAgentChat />);
    expect(screen.getByText('Step 2 · Writer')).toBeInTheDocument();
  });

  it('shows error message', () => {
    mockError = 'Something went wrong';
    render(<DeepAgentChat />);
    expect(screen.getByText('Something went wrong')).toBeInTheDocument();
  });

  it('shows follow-up input when done', () => {
    mockPlanStatus = 'done';
    render(<DeepAgentChat />);
    expect(
      screen.getByPlaceholderText(/Ask a follow-up/),
    ).toBeInTheDocument();
  });

  it('shows status badge for planning', () => {
    mockPlanStatus = 'planning';
    render(<DeepAgentChat />);
    expect(screen.getByText('Planning...')).toBeInTheDocument();
  });

  it('shows status badge for awaiting approval', () => {
    mockPlanStatus = 'awaiting_approval';
    render(<DeepAgentChat />);
    expect(screen.getByText('Awaiting approval')).toBeInTheDocument();
  });

  it('shows status badge for executing', () => {
    mockPlanStatus = 'executing';
    render(<DeepAgentChat />);
    expect(screen.getByText('Executing...')).toBeInTheDocument();
  });

  it('shows status badge for complete', () => {
    mockPlanStatus = 'done';
    mockMessages = [{
      id: 'm', role: 'assistant', content: 'All steps are done.', messageType: 'execution_done', timestamp: '2026-12-01T10:00:00Z',
    }];
    render(<DeepAgentChat />);
    expect(screen.getByText('Complete')).toBeInTheDocument();
  });

  it('renders step result messages with step label', () => {
    mockMessages = [
      {
        id: '4',
        role: 'assistant',
        content: 'Step 1 output here',
        messageType: 'step_result',
        metadata: { step: 1 },
        timestamp: new Date().toISOString(),
      },
    ];
    render(<DeepAgentChat />);
    expect(screen.getByText('Step 1 output here')).toBeInTheDocument();
    expect(screen.getByText('Step 1 result')).toBeInTheDocument();
  });

  it('shows status badge for awaiting clarification', () => {
    mockPlanStatus = 'awaiting_clarification';
    render(<DeepAgentChat />);
    expect(screen.getByText('Needs clarification')).toBeInTheDocument();
  });

  it('shows input with clarification placeholder when awaiting clarification', () => {
    mockPlanStatus = 'awaiting_clarification';
    render(<DeepAgentChat />);
    expect(
      screen.getByPlaceholderText(/Answer the questions above/),
    ).toBeInTheDocument();
  });

  it('renders clarification messages with numbered questions', () => {
    mockMessages = [
      {
        id: '5',
        role: 'assistant',
        content: 'I need some details:',
        messageType: 'clarification',
        questions: [{ question: 'What is the target audience?', options: [] }, { question: 'Which format?', options: [] }],
        timestamp: new Date().toISOString(),
      },
    ];
    mockPlanStatus = 'done';
    render(<DeepAgentChat />);
    expect(screen.getByText('I need some details:')).toBeInTheDocument();
    expect(screen.getByText('What is the target audience?')).toBeInTheDocument();
    expect(screen.getByText('Which format?')).toBeInTheDocument();
  });

  it('renders step_result with object content safely (no crash)', () => {
    mockMessages = [
      {
        id: '6',
        role: 'assistant',
        content: JSON.stringify({ query: 'search term' }),
        messageType: 'step_result',
        metadata: { step: 1 },
        timestamp: new Date().toISOString(),
      },
    ];
    render(<DeepAgentChat />);
    expect(screen.getByText(/search term/)).toBeInTheDocument();
  });

  it('renders plan card with object expected_input safely', () => {
    const plan: DeepAgentPlan = {
      reasoning: 'Will search',
      steps: [
        {
          step_number: 1,
          agent_id: 'a1',
          agent_name: 'Searcher',
          description: 'Search for data',
          expected_input: JSON.stringify({ query: 'restaurants in Athens' }),
        },
      ],
    };
    mockMessages = [
      {
        id: '7',
        role: 'assistant',
        content: 'Plan ready',
        messageType: 'plan',
        plan,
        timestamp: new Date().toISOString(),
      },
    ];
    mockPlanStatus = 'awaiting_approval';
    mockCurrentPlan = plan;

    render(<DeepAgentChat />);
    expect(screen.getByText(/restaurants in Athens/)).toBeInTheDocument();
  });

  it('can approve only the newest plan', () => {
    const planned = (id: string, reasoning: string): DeepAgentChatMessage => ({
      id, role: 'assistant', content: 'Plan', messageType: 'plan', timestamp: '', plan: { reasoning, steps: [] },
    });
    mockMessages = [planned('1', 'The old one'), planned('2', 'The new one')];
    mockPlanStatus = 'awaiting_approval';
    render(<DeepAgentChat />);
    expect(screen.getByText('The old one')).toBeInTheDocument();
    expect(screen.getAllByText('Approve Plan')).toHaveLength(1);
    const newest = screen.getByText('The new one');
    expect(newest.compareDocumentPosition(screen.getByText('Approve Plan')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getAllByText('Request Changes')).toHaveLength(1);
  });

  it('names what a screen reader cannot see, and reads an error out', () => {
    mockPlanStatus = 'error';
    mockError = 'No model.';
    render(<DeepAgentChat />);
    expect(screen.getByRole('alert')).toHaveTextContent('No model.');
    fireEvent.change(screen.getByRole('textbox', { name: 'Message' }), { target: { value: 'Again' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(mockSendMessage).toHaveBeenCalledWith('Again', { attachments: [] });
  });

  describe('questions of a clarification', () => {
    const asked = (id: string, messageType: 'clarification' | 'step_clarification', question: string): DeepAgentChatMessage => ({
      id, role: 'assistant', content: 'I need some details:', messageType, timestamp: '',
      questions: [{ question, options: ['Yes', 'No'] }],
    });

    it('asks only the newest open one, one question at a time, instead of the message box', async () => {
      mockMessages = [asked('1', 'clarification', 'Old question?'), asked('2', 'clarification', 'New question?')];
      mockPlanStatus = 'awaiting_clarification';
      render(<DeepAgentChat />);
      expect(screen.getAllByRole('radiogroup')).toHaveLength(1);
      expect(screen.getByText('Old question?')).toBeInTheDocument();
      expect(screen.queryByRole('textbox', { name: 'Message' })).not.toBeInTheDocument();

      fireEvent.click(screen.getByRole('radio', { name: 'No' }));
      fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
      expect(mockSendMessage).toHaveBeenCalledWith('1. New question?\nAnswer: No');
    });

    it('asks the questions of an agent while the plan waits for the answer', () => {
      mockMessages = [asked('1', 'step_clarification', 'Which file?')];
      mockPlanStatus = 'awaiting_step_clarification';
      render(<DeepAgentChat />);
      expect(screen.getByRole('radiogroup')).toBeInTheDocument();
    });

    it('only lists answered questions', () => {
      mockMessages = [asked('1', 'clarification', 'Old question?'), asked('2', 'step_clarification', 'Which file?')];
      mockPlanStatus = 'executing';
      render(<DeepAgentChat />);
      expect(screen.queryByRole('radiogroup')).not.toBeInTheDocument();
      expect(screen.getByText('Which file?')).toBeInTheDocument();
    });
  });

  it('shows the files of a message of the person', () => {
    mockPlanStatus = 'done';
    mockMessages = [{
      id: 'u1', role: 'user', content: 'Sum it up', messageType: 'message', timestamp: 'x',
      metadata: { query_attachments: [{ file_url: '', file_type: 'pdf', mime_type: 'application/pdf', original_name: 'report.pdf' }] },
    }];
    render(<DeepAgentChat />);
    expect(screen.getByText('report.pdf')).toBeInTheDocument();
  });
});
