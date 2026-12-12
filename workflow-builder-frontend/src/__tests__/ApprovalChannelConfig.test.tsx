import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ApprovalChannelConfig from '../components/shared/ApprovalChannelConfig';
import { useChannelStore } from '../stores/channelStore';
import { useRolesStore } from '../stores/rolesStore';
import type { TriggerChannel } from '../types/channel';

const channel = (over: Partial<TriggerChannel>): TriggerChannel => ({
  id: 'x', channel_type: 'slack', name: 'x', config: {}, is_shared: true, llm_config_id: null,
  is_active: true, setup_urls: null, created_at: '', updated_at: null, ...over,
});

const ALL = [
  channel({ id: 'good', name: 'Team bot' }),
  channel({ id: 'off', name: 'Off bot', is_active: false }),
  channel({ id: 'own', name: 'Private bot', is_shared: false }),
  channel({ id: 'tg', name: 'Telegram bot', channel_type: 'telegram' }),
];

const bots = () =>
  Array.from((screen.getByLabelText('Slack Bot') as HTMLSelectElement).options).map((o) => o.text);

describe('ApprovalChannelConfig', () => {
  const onChange = vi.fn();
  const fetchChannels = vi.fn().mockResolvedValue(undefined);

  beforeEach(() => {
    vi.clearAllMocks();
    useChannelStore.setState({ channels: ALL, loading: false, error: null, fetchChannels });
    useRolesStore.setState({
      operationalRoles: [{ id: 'r1', name: 'Finance', description: '', members: [] }] as never,
      fetchOperationalRoles: vi.fn().mockResolvedValue(undefined),
    });
  });

  it('lists only active shared Slack bots', () => {
    render(<ApprovalChannelConfig value={{ notification_channel: 'slack' }} onChange={onChange} />);
    expect(bots()).toEqual(['Select a Slack bot...', 'Team bot']);
  });

  it('stores the bot as slack_bot_id', async () => {
    const user = userEvent.setup();
    render(<ApprovalChannelConfig value={{ notification_channel: 'slack' }} onChange={onChange} />);
    await user.selectOptions(screen.getByLabelText('Slack Bot'), 'good');
    expect(onChange).toHaveBeenCalledWith({ slack_bot_id: 'good' });
  });

  it('says where to add a bot when there is none', () => {
    useChannelStore.setState({ channels: ALL.slice(1) });
    render(<ApprovalChannelConfig value={{ notification_channel: 'slack' }} onChange={onChange} />);
    expect(screen.getByText('Add a shared Slack bot under Channels first.')).toBeInTheDocument();
    expect(screen.queryByLabelText('Slack Bot')).not.toBeInTheDocument();
  });

  it('does not claim there is none while the list loads or failed', () => {
    useChannelStore.setState({ channels: [], loading: true });
    const { rerender } = render(
      <ApprovalChannelConfig value={{ notification_channel: 'slack' }} onChange={onChange} />,
    );
    expect(screen.getByText('Loading Slack bots...')).toBeInTheDocument();

    useChannelStore.setState({ loading: false, error: 'Network Error' });
    rerender(<ApprovalChannelConfig value={{ notification_channel: 'slack' }} onChange={onChange} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Network Error');
    expect(screen.queryByText(/Add a shared Slack bot/)).not.toBeInTheDocument();
  });

  it('shows that a chosen bot is no longer available', () => {
    render(
      <ApprovalChannelConfig value={{ notification_channel: 'slack', slack_bot_id: 'off' }} onChange={onChange} />,
    );
    expect(screen.getByLabelText('Slack Bot')).toHaveValue('off');
    expect(bots()).toContain('Off bot (not available)');
  });

  it('says who may approve in Slack and offers the role there too', async () => {
    const user = userEvent.setup();
    render(<ApprovalChannelConfig value={{ notification_channel: 'slack' }} onChange={onChange} />);
    expect(screen.getByText('Anyone in this Slack channel can approve.')).toBeInTheDocument();
    expect(screen.getByText('They can also approve in the app.')).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText('Approver Operational Role'), 'r1');
    expect(onChange).toHaveBeenCalledWith({ operational_role_id: 'r1' });
  });

  it('forgets the Slack choice when the approvals page is chosen', async () => {
    const user = userEvent.setup();
    render(
      <ApprovalChannelConfig value={{ notification_channel: 'slack', slack_bot_id: 'good' }} onChange={onChange} />,
    );
    await user.selectOptions(screen.getByLabelText('Notification Channel'), 'approvals_page');
    expect(onChange).toHaveBeenCalledWith({
      notification_channel: 'approvals_page', slack_bot_id: undefined, slack_channel_id: undefined,
    });
  });
});
