import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AddChannelModal from '../components/modals/AddChannelModal';
import * as channelApi from '../api/channels';
import { useChannelStore } from '../stores/channelStore';
import { useLLMStore } from '../stores/llmStore';
import { useUIStore } from '../stores/uiStore';
import { traces } from './traces';
import type { TriggerChannel } from '../types/channel';
import { askFirst } from '../components/shared/askFirst';

vi.mock('../components/shared/askFirst', () => ({ askFirst: vi.fn() }));

vi.mock('../api/channels');

const URLS = {
  events: 'https://omen.example/webhooks/slack/k1/events',
  interactivity: 'https://omen.example/webhooks/slack/k1/interactivity',
};

const slack = (over: Partial<TriggerChannel> = {}): TriggerChannel => ({
  id: 'ch-1',
  channel_type: 'slack',
  name: 'Team bot',
  config: { bot_token_set: true, signing_secret_set: true },
  is_shared: true,
  llm_config_id: null,
  is_active: false,
  setup_urls: null,
  created_at: '2026-12-13T00:00:00Z',
  updated_at: null,
  ...over,
});

const connected = slack({
  is_active: true,
  setup_urls: URLS,
  config: { bot_token_set: true, signing_secret_set: true, bot_name: 'omen', team_name: 'Acme' },
});

const onClose = vi.fn();
const show = (existing: TriggerChannel | null = null) =>
  render(<AddChannelModal open onClose={onClose} existingChannel={existing} />);

async function fillSlack(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(screen.getByLabelText('Channel Type'), 'slack');
  await user.type(screen.getByLabelText('Name'), 'Team bot');
  await user.type(screen.getByLabelText('Bot token'), 'xoxb-typed');
  await user.type(screen.getByLabelText('Signing secret'), 'typed-secret');
}

describe('AddChannelModal', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(channelApi.listChannels).mockResolvedValue([connected]);
    vi.mocked(channelApi.createChannel).mockResolvedValue(slack());
    vi.mocked(channelApi.updateChannel).mockResolvedValue(slack());
    vi.mocked(channelApi.activateChannel).mockResolvedValue({
      id: 'ch-1', is_active: true, message: 'slack channel activated', setup_urls: URLS,
    });
    useChannelStore.setState({ channels: [], loading: false, error: null });
    useLLMStore.setState({ configs: [], fetchConfigs: vi.fn().mockResolvedValue(undefined) });
    useUIStore.setState({ toasts: [] });
  });

  it('offers exactly Telegram and Slack', () => {
    show();
    const options = Array.from((screen.getByLabelText('Channel Type') as HTMLSelectElement).options);
    expect(options.map((o) => o.value)).toEqual(['telegram', 'slack']);
  });

  it('asks Slack for a bot token and a signing secret, both masked', async () => {
    const user = userEvent.setup();
    show();
    expect(screen.queryByLabelText('Signing secret')).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('Channel Type'), 'slack');

    expect(screen.getByLabelText('Bot token')).toHaveAttribute('type', 'password');
    expect(screen.getByLabelText('Signing secret')).toHaveAttribute('type', 'password');
  });

  it('cannot be sent before every secret is typed', async () => {
    const user = userEvent.setup();
    show();
    await user.selectOptions(screen.getByLabelText('Channel Type'), 'slack');
    await user.type(screen.getByLabelText('Name'), 'Team bot');
    await user.type(screen.getByLabelText('Bot token'), 'xoxb-typed');
    expect(screen.getByRole('button', { name: 'Add Channel' })).toBeDisabled();
    await user.type(screen.getByLabelText('Signing secret'), 's');
    expect(screen.getByRole('button', { name: 'Add Channel' })).toBeEnabled();
  });

  it('connects the bot and shows who it is and both URLs', async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
    show();
    await fillSlack(user);
    await user.click(screen.getByRole('button', { name: 'Add Channel' }));

    expect(await screen.findByText('Connected as @omen in Acme')).toBeInTheDocument();
    expect(channelApi.createChannel).toHaveBeenCalledWith({
      channel_type: 'slack',
      name: 'Team bot',
      config: { bot_token: 'xoxb-typed', signing_secret: 'typed-secret' },
      llm_config_id: null,
    });
    expect(channelApi.activateChannel).toHaveBeenCalledWith('ch-1');
    expect(screen.getByLabelText('Event Subscriptions URL')).toHaveValue(URLS.events);
    expect(screen.getByLabelText('Interactivity URL')).toHaveValue(URLS.interactivity);
    expect(screen.getByText('One Slack app can serve only one connection.')).toBeInTheDocument();
    expect(document.body.innerHTML).not.toContain('xoxb-typed');

    await user.click(screen.getByRole('button', { name: 'Copy Event Subscriptions URL' }));
    expect(writeText).toHaveBeenLastCalledWith(URLS.events);
    expect(await screen.findByText('Copied')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Copy Interactivity URL' }));
    expect(writeText).toHaveBeenLastCalledWith(URLS.interactivity);
  });

  it('says how to copy when the browser does not allow it', async () => {
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'));
    show(connected);
    await user.click(screen.getByRole('button', { name: 'Copy Interactivity URL' }));
    expect(await screen.findByText('Press Ctrl+C or Cmd+C to copy.')).toBeInTheDocument();
    expect(screen.getByLabelText('Interactivity URL')).toHaveFocus();
  });

  it('closes after a Telegram bot is connected', async () => {
    const user = userEvent.setup();
    const telegram = slack({ channel_type: 'telegram', config: { bot_token_set: true } });
    vi.mocked(channelApi.createChannel).mockResolvedValue(telegram);
    vi.mocked(channelApi.listChannels).mockResolvedValue([{ ...telegram, is_active: true }]);
    show();
    await user.type(screen.getByLabelText('Name'), 'Team bot');
    await user.type(screen.getByLabelText('Bot token'), '1:abc');
    await user.click(screen.getByRole('button', { name: 'Add Channel' }));

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(useUIStore.getState().toasts[0].message).toBe('Team bot is connected');
  });

  // The page keeps this component, so a secret would stay in it after it closes.
  it.each([
    ['Cancel', (user: ReturnType<typeof userEvent.setup>) => user.click(screen.getByRole('button', { name: 'Cancel' }))],
    ['Escape', (user: ReturnType<typeof userEvent.setup>) => user.keyboard('{Escape}')],
  ])('forgets the secrets on %s', async (_how, leave) => {
    vi.mocked(askFirst).mockReset().mockResolvedValue(true); // what was typed is only given up when the person says so
    const user = userEvent.setup();
    const left = traces();
    show();
    await fillSlack(user);
    await leave(user);
    expect(left()).not.toMatch(/xoxb-typed|typed-secret/);
    expect(onClose).toHaveBeenCalled();
    expect(screen.getByLabelText('Bot token')).toHaveValue('');
    expect(screen.getByLabelText('Signing secret')).toHaveValue('');
  });

  it('keeps the typed secrets, and the dialog, when Escape is answered with "no"', async () => {
    const ask = vi.mocked(askFirst).mockReset().mockResolvedValue(false);
    const user = userEvent.setup();
    show();
    await fillSlack(user);
    await user.keyboard('{Escape}');
    expect(ask).toHaveBeenCalledTimes(1);
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Bot token')).toHaveValue('xoxb-typed');
  });

  it('forgets the secrets after saving changes', async () => {
    const user = userEvent.setup();
    show(connected);
    await user.type(screen.getByLabelText('Bot token'), 'xoxb-new');
    await user.click(screen.getByRole('button', { name: 'Save Changes' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(screen.getByLabelText('Bot token')).toHaveValue('');
  });

  describe('when the service refuses it', () => {
    const REFUSED = 'Slack rejected the bot token: invalid_auth';

    it("shows the server's message and keeps what was typed", async () => {
      const user = userEvent.setup();
      vi.mocked(channelApi.activateChannel).mockRejectedValue(new Error(REFUSED));
      show();
      await fillSlack(user);
      await user.click(screen.getByRole('button', { name: 'Add Channel' }));

      expect(await screen.findByRole('alert')).toHaveTextContent(REFUSED);
      expect(screen.getByRole('alert')).toHaveTextContent('The channel is saved but not connected.');
      expect(screen.getByLabelText('Name')).toHaveValue('Team bot');
      expect(screen.getByLabelText('Bot token')).toHaveValue('xoxb-typed');
      expect(screen.getByLabelText('Signing secret')).toHaveValue('typed-secret');
      expect(onClose).not.toHaveBeenCalled();
    });

    it('tries again with the same channel', async () => {
      const user = userEvent.setup();
      vi.mocked(channelApi.activateChannel).mockRejectedValueOnce(new Error(REFUSED));
      show();
      await fillSlack(user);
      await user.click(screen.getByRole('button', { name: 'Add Channel' }));
      await screen.findByRole('alert');

      await user.clear(screen.getByLabelText('Bot token'));
      await user.type(screen.getByLabelText('Bot token'), 'xoxb-second');
      await user.click(screen.getByRole('button', { name: 'Try again' }));

      expect(await screen.findByText('Connected as @omen in Acme')).toBeInTheDocument();
      expect(channelApi.createChannel).toHaveBeenCalledTimes(1);
      expect(channelApi.updateChannel).toHaveBeenCalledWith('ch-1', {
        name: 'Team bot',
        config: { bot_token: 'xoxb-second', signing_secret: 'typed-secret' },
      });
    });

    it('does not say it is saved when creating failed', async () => {
      const user = userEvent.setup();
      vi.mocked(channelApi.createChannel).mockRejectedValue(new Error('Builder role or higher required'));
      show();
      await fillSlack(user);
      await user.click(screen.getByRole('button', { name: 'Add Channel' }));

      expect(await screen.findByRole('alert')).toHaveTextContent('Builder role or higher required');
      expect(screen.getByRole('alert')).not.toHaveTextContent('is saved');
    });
  });

  describe('editing', () => {
    it('never fills in a secret, and sends none that was not typed', async () => {
      const user = userEvent.setup();
      show(connected);

      for (const label of ['Bot token', 'Signing secret']) {
        expect(screen.getByLabelText(label)).toHaveValue('');
        expect(screen.getByLabelText(label)).toHaveAttribute(
          'placeholder', 'Saved. Leave blank to keep it.',
        );
      }
      await user.type(screen.getByLabelText('Name'), ' 2');
      await user.click(screen.getByRole('button', { name: 'Save Changes' }));

      await waitFor(() => expect(onClose).toHaveBeenCalled());
      expect(channelApi.updateChannel).toHaveBeenCalledWith('ch-1', { name: 'Team bot 2' });
      expect(channelApi.activateChannel).not.toHaveBeenCalled();
    });

    it('shows the setup of a connected bot', () => {
      show(connected);
      expect(screen.getByText('Connected as @omen in Acme')).toBeInTheDocument();
      expect(screen.getByLabelText('Event Subscriptions URL')).toHaveValue(URLS.events);
    });

    it('does not call a switched-off bot connected', () => {
      show({ ...connected, is_active: false });
      expect(screen.queryByText(/Connected as/)).not.toBeInTheDocument();
      expect(screen.getByText('Switched off. It was connected as @omen in Acme.')).toBeInTheDocument();
    });

    it('offers no empty routing model when one is stored, because it cannot be cleared', () => {
      useLLMStore.setState({
        configs: [{ id: 'llm-1', vendor_name: 'openai', name: 'gpt', type: 'chat' }] as never,
      });
      show({ ...connected, llm_config_id: 'llm-1' });
      const options = Array.from((screen.getByLabelText('Routing Agent LLM') as HTMLSelectElement).options);
      expect(options.map((o) => o.value)).toEqual(['llm-1']);
    });

    it("shows the server's message and keeps what was typed", async () => {
      const user = userEvent.setup();
      vi.mocked(channelApi.updateChannel).mockRejectedValue(new Error('Slack rejected the bot token: x'));
      show(connected);
      await user.type(screen.getByLabelText('Bot token'), 'xoxb-new');
      await user.click(screen.getByRole('button', { name: 'Save Changes' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Slack rejected the bot token: x');
      expect(screen.getByLabelText('Bot token')).toHaveValue('xoxb-new');
    });
  });

  afterEach(() => vi.restoreAllMocks());
});
