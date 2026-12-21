import { afterEach, describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ScheduleModal from '../components/dashboard/ScheduleModal';
import type { WorkflowSchedule } from '../types/schedule';

const mockOnSave = vi.fn().mockResolvedValue(undefined);
const mockOnDelete = vi.fn().mockResolvedValue(undefined);
const mockOnClose = vi.fn();

const defaultProps = {
  open: true,
  onClose: mockOnClose,
  onSave: mockOnSave,
  onDelete: mockOnDelete,
  currentSchedule: null as WorkflowSchedule | null,
};

const makeSchedule = (overrides: Partial<WorkflowSchedule> = {}): WorkflowSchedule => ({
  id: 'sched-1',
  workflow_id: 'wf-1',
  enabled: true,
  interval_preset: '1h',
  cron_expression: null,
  prompt: '',
  start_at: '2026-03-09T12:00:00Z',
  end_at: null,
  next_run_at: '2026-03-09T13:00:00Z',
  last_run_at: null,
  created_at: '2026-03-09T12:00:00Z',
  updated_at: null,
  ...overrides,
});

describe('ScheduleModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders with title when open', () => {
    render(<ScheduleModal {...defaultProps} />);
    expect(screen.getByText('Schedule Workflow')).toBeInTheDocument();
  });

  it('does not render when closed', () => {
    render(<ScheduleModal {...defaultProps} open={false} />);
    expect(screen.queryByText('Schedule Workflow')).not.toBeInTheDocument();
  });

  it('renders the interval dropdown with all options', () => {
    render(<ScheduleModal {...defaultProps} />);
    const select = screen.getByLabelText('Run interval');
    expect(select).toBeInTheDocument();
    expect(screen.getByText('Every 1 minute')).toBeInTheDocument();
    expect(screen.getByText('Every 15 minutes')).toBeInTheDocument();
    expect(screen.getByText('Every 30 minutes')).toBeInTheDocument();
    expect(screen.getByText('Every 1 hour')).toBeInTheDocument();
    expect(screen.getByText('Every 12 hours')).toBeInTheDocument();
    expect(screen.getByText('Every 1 day')).toBeInTheDocument();
    expect(screen.getByText('Every 3 days')).toBeInTheDocument();
    expect(screen.getByText('Every 1 week')).toBeInTheDocument();
    expect(screen.getByText('Every 2 weeks')).toBeInTheDocument();
    expect(screen.getByText('Every 1 month')).toBeInTheDocument();
    expect(screen.getByText('Every 1 year')).toBeInTheDocument();
    expect(screen.getByText('Custom (cron)')).toBeInTheDocument();
  });

  it('does not show cron input for preset intervals', () => {
    render(<ScheduleModal {...defaultProps} />);
    expect(screen.queryByPlaceholderText('* * * * *')).not.toBeInTheDocument();
  });

  it('shows cron input when custom is selected', async () => {
    const user = userEvent.setup();
    render(<ScheduleModal {...defaultProps} />);

    const select = screen.getByLabelText('Run interval');
    await user.selectOptions(select, 'custom');

    expect(screen.getByPlaceholderText('* * * * *')).toBeInTheDocument();
    expect(screen.getByText('Cron expression')).toBeInTheDocument();
  });

  it('toggles cron info tooltip on info icon click', async () => {
    const user = userEvent.setup();
    render(<ScheduleModal {...defaultProps} />);

    const select = screen.getByLabelText('Run interval');
    await user.selectOptions(select, 'custom');

    expect(screen.queryByText('Cron format: * * * * *')).not.toBeInTheDocument();

    const infoBtn = screen.getByTitle('Cron syntax help');
    await user.click(infoBtn);

    expect(screen.getByText('Cron format: * * * * *')).toBeInTheDocument();
    expect(screen.getByText('Minute')).toBeInTheDocument();
    expect(screen.getByText('Hour')).toBeInTheDocument();
    expect(screen.getByText('Day of Month')).toBeInTheDocument();
    expect(screen.getByText('Month')).toBeInTheDocument();
    expect(screen.getByText('Day of Week')).toBeInTheDocument();
  });

  it('renders start and end date fields', () => {
    render(<ScheduleModal {...defaultProps} />);
    expect(screen.getByLabelText('Starting from')).toBeInTheDocument();
    expect(screen.getByLabelText('Ending on (optional)')).toBeInTheDocument();
  });

  it('shows indefinite message when no end date', () => {
    render(<ScheduleModal {...defaultProps} />);
    expect(
      screen.getByText(/No end date — runs indefinitely until manually stopped/)
    ).toBeInTheDocument();
  });

  it('renders "Set Schedule" button for new schedule', () => {
    render(<ScheduleModal {...defaultProps} />);
    expect(screen.getByText('Set Schedule')).toBeInTheDocument();
  });

  it('renders "Update Schedule" and "Remove Schedule" for existing schedule', () => {
    render(<ScheduleModal {...defaultProps} currentSchedule={makeSchedule()} />);
    expect(screen.getByText('Update Schedule')).toBeInTheDocument();
    expect(screen.getByText('Remove Schedule')).toBeInTheDocument();
  });

  it('renders prompt textarea', () => {
    render(<ScheduleModal {...defaultProps} />);
    expect(screen.getByLabelText('Prompt')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Enter the prompt to send when this schedule triggers...')).toBeInTheDocument();
  });

  it('populates prompt from existing schedule', () => {
    const sched = makeSchedule({ prompt: 'Run daily report' });
    render(<ScheduleModal {...defaultProps} currentSchedule={sched} />);
    const textarea = screen.getByLabelText('Prompt') as HTMLTextAreaElement;
    expect(textarea.value).toBe('Run daily report');
  });

  it('calls onSave with prompt value', async () => {
    const user = userEvent.setup();
    render(<ScheduleModal {...defaultProps} />);

    const textarea = screen.getByLabelText('Prompt');
    await user.type(textarea, 'Check system health');

    await user.click(screen.getByText('Set Schedule'));

    await waitFor(() => {
      expect(mockOnSave).toHaveBeenCalledTimes(1);
      const callArgs = mockOnSave.mock.calls[0][0];
      expect(callArgs.interval_preset).toBe('30m');
      expect(callArgs.prompt).toBe('Check system health');
      expect(callArgs.start_at).toBeTruthy();
    });
  });

  it('calls onSave with correct data on save', async () => {
    const user = userEvent.setup();
    render(<ScheduleModal {...defaultProps} />);

    await user.click(screen.getByText('Set Schedule'));

    await waitFor(() => {
      expect(mockOnSave).toHaveBeenCalledTimes(1);
      const callArgs = mockOnSave.mock.calls[0][0];
      expect(callArgs.interval_preset).toBe('30m');
      expect(callArgs.start_at).toBeTruthy();
    });
  });

  it('calls onDelete when Remove Schedule is clicked', async () => {
    const user = userEvent.setup();
    render(<ScheduleModal {...defaultProps} currentSchedule={makeSchedule()} />);

    await user.click(screen.getByText('Remove Schedule'));

    await waitFor(() => {
      expect(mockOnDelete).toHaveBeenCalledTimes(1);
    });
  });

  it('calls onClose when Cancel is clicked', async () => {
    const user = userEvent.setup();
    render(<ScheduleModal {...defaultProps} />);

    await user.click(screen.getByText('Cancel'));
    expect(mockOnClose).toHaveBeenCalledTimes(1);
  });

  it('populates fields from existing schedule', () => {
    const sched = makeSchedule({
      interval_preset: '12h',
      start_at: '2026-06-15T08:00:00Z',
    });
    render(<ScheduleModal {...defaultProps} currentSchedule={sched} />);
    const select = screen.getByLabelText('Run interval') as HTMLSelectElement;
    expect(select.value).toBe('12h');
  });

  it('disables save button when custom is selected but cron is empty', async () => {
    const user = userEvent.setup();
    render(<ScheduleModal {...defaultProps} />);

    const select = screen.getByLabelText('Run interval');
    await user.selectOptions(select, 'custom');

    const saveButton = screen.getByText('Set Schedule');
    expect(saveButton).toBeDisabled();
  });

  describe.each([
    ['America/Los_Angeles', '2026-03-09T05:00'], ['Europe/Athens', '2026-03-09T14:00'], ['Asia/Kolkata', '2026-03-09T17:30'],
  ])('in %s', (zone, shown) => {
    const home = process.env.TZ;
    beforeEach(() => { process.env.TZ = zone; });
    afterEach(() => {
      if (home === undefined) delete process.env.TZ;
      else process.env.TZ = home;
    });

    it('shows the start in the time of the person, and saves the same moment again', async () => {
      render(<ScheduleModal {...defaultProps} currentSchedule={makeSchedule({ end_at: '2026-07-01T00:30:00Z' })} />);
      expect(screen.getByLabelText(/start/i)).toHaveValue(shown);
      await userEvent.click(screen.getByRole('button', { name: /save|update/i }));
      expect(mockOnSave).toHaveBeenCalledWith(expect.objectContaining({
        start_at: '2026-03-09T12:00:00.000Z', end_at: '2026-07-01T00:30:00.000Z',
      }));
    });
  });

  describe('the accounts a scheduled run uses', () => {
    it('names whose connected accounts it runs with', () => {
      render(<ScheduleModal {...defaultProps} currentSchedule={makeSchedule({ runs_as: 'ana@example.com' })} />);
      expect(screen.getByText('Runs with the connected accounts of ana@example.com')).toBeInTheDocument();
    });

    it('says nothing extra without a name or a schedule', () => {
      const { rerender } = render(<ScheduleModal {...defaultProps} currentSchedule={makeSchedule({ runs_as: null })} />);
      expect(screen.queryByText(/connected accounts/)).not.toBeInTheDocument();
      rerender(<ScheduleModal {...defaultProps} />);
      expect(screen.queryByText(/connected accounts/)).not.toBeInTheDocument();
    });

    it('warns in words that runs are paused until it is saved again', () => {
      render(<ScheduleModal {...defaultProps} currentSchedule={makeSchedule({ needs_resave: true })} />);
      expect(screen.getByRole('alert')).toHaveTextContent(
        'This workflow changed since the schedule was saved, so scheduled runs are paused. Save the schedule to run it with your accounts.',
      );
    });

    it('does not warn when nothing changed', () => {
      render(<ScheduleModal {...defaultProps} currentSchedule={makeSchedule({ needs_resave: false })} />);
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
  });
});
