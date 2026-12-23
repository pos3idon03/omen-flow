import { useState, type ComponentProps } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import WorkflowNodeConfigTabs from '../components/editor/WorkflowNodeConfigTabs';
import SkillApprovalModal from '../components/modals/SkillApprovalModal';
import { useChannelStore } from '../stores/channelStore';
import { useLLMStore } from '../stores/llmStore';
import { usePromptStore } from '../stores/promptStore';
import { useRAGStore } from '../stores/ragStore';
import { useRolesStore } from '../stores/rolesStore';
import { useTemplateStore } from '../stores/templateStore';
import { useToolStore } from '../stores/toolStore';
import { asRole } from './asRole';

let saved: Record<string, unknown>;
let change: (config: Record<string, unknown>) => void;

type Around = Pick<ComponentProps<typeof WorkflowNodeConfigTabs>, 'hasPlainArrow' | 'workflowNodes'>;

function Editor({ config: initial, ...around }: { config: Record<string, unknown> } & Around) {
  const [config, setConfig] = useState(initial);
  [saved, change] = [config, setConfig];
  return (
    <WorkflowNodeConfigTabs
      {...around}
      mode="edit" nodeType="human" name="Check" description="" config={config} saving={false}
      onNameChange={vi.fn()} onDescriptionChange={vi.fn()} onConfigChange={setConfig} onSave={vi.fn()}
    />
  );
}

const showSettings = async (config: Record<string, unknown> = {}, around: Around = {}) => {
  render(<Editor config={config} {...around} />);
  await userEvent.click(screen.getByRole('button', { name: 'Config' }));
};
const amount = () => screen.getByLabelText('Expires after');
const unit = () => screen.getByLabelText('Unit');
const save = () => screen.getByRole('button', { name: 'Save Changes' });

describe('how long an Approval may wait', () => {
  beforeEach(() => {
    asRole('Builder');
    const nothing = vi.fn().mockResolvedValue(undefined);
    useToolStore.setState({ fetchTools: nothing });
    usePromptStore.setState({ fetchPrompts: nothing });
    useRAGStore.setState({ fetchStores: nothing });
    useChannelStore.setState({ fetchChannels: nothing });
    useTemplateStore.setState({ fetchTemplates: nothing });
    useLLMStore.setState({ fetchConfigs: nothing });
    useRolesStore.setState({ fetchOperationalRoles: nothing });
  });

  it('is without a limit until one is set, and says what a limit does', async () => {
    await showSettings();
    expect(amount()).toHaveValue('');
    expect(amount()).toHaveAccessibleDescription(/empty.*never expires.*counts as rejected/i);
    expect(amount()).toBeValid();
    expect(save()).toBeEnabled();
  });

  it.each([
    ['30', 'minutes', 30], ['1.5', 'hours', 90], ['1.1', 'hours', 66], ['365', 'days', 525_600],
  ])('is stored in minutes: %s %s', async (text, name, minutes) => {
    await showSettings({ operational_role_id: 'r1' });
    await userEvent.selectOptions(unit(), name);
    await userEvent.type(amount(), text);
    expect(saved).toEqual({ operational_role_id: 'r1', expires_after_minutes: minutes });
    expect(amount()).toHaveValue(text);
    expect(save()).toBeEnabled();
  });

  it.each([
    [45, '45', 'minutes'], [90, '90', 'minutes'], [120, '2', 'hours'], [2880, '2', 'days'],
  ])('shows %i stored minutes in the largest unit that fits', async (minutes, text, name) => {
    await showSettings({ expires_after_minutes: minutes });
    expect(amount()).toHaveValue(text);
    expect(unit()).toHaveDisplayValue(name);
  });

  it('counts again with another unit, and has no limit again when it is emptied', async () => {
    await showSettings({ expires_after_minutes: 120 });
    await userEvent.selectOptions(unit(), 'days');
    expect(saved.expires_after_minutes).toBe(2880);
    await userEvent.clear(amount());
    expect(saved.expires_after_minutes).toBeUndefined();
    expect(save()).toBeEnabled();
  });

  it.each([
    ['0', 'hours', /above 0/], ['-1', 'days', /above 0/], ['0.5', 'minutes', /whole number of minutes/],
    ['366', 'days', /365 days/], ['soon', 'hours', /Write a number/],
  ])('refuses %s %s, and still says why after another tab', async (text, name, why) => {
    await showSettings();
    await userEvent.selectOptions(unit(), name);
    await userEvent.type(amount(), text);
    expect(amount()).toBeInvalid();
    expect(amount()).toHaveAccessibleDescription(why);
    expect(save()).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'General' }));
    await userEvent.click(screen.getByRole('button', { name: 'Config' }));
    expect(amount()).toHaveAccessibleDescription(why);
    expect(amount()).toHaveValue(text);
  });

  it('is offered for Slack too', async () => {
    await showSettings({ notification_channel: 'slack' });
    expect(amount()).toBeInTheDocument();
  });

  it.each([['chat', 0], ['trigger', 'soon']])(
    'is not offered where the sender is asked (%s), and what cannot be saved goes', async (notification_channel, typed) => {
      await showSettings({ expires_after_minutes: typed });
      expect(save()).toBeDisabled();
      act(() => change({ ...saved, notification_channel }));
      expect(screen.queryByLabelText('Expires after')).not.toBeInTheDocument();
      expect(saved).toEqual({ notification_channel, expires_after_minutes: undefined });
      expect(save()).toBeEnabled();
    },
  );

  it('drops an invalid period that is stored where the sender is asked, and leaves a valid one', async () => {
    await showSettings({ notification_channel: 'chat', expires_after_minutes: 0.5 });
    expect(saved.expires_after_minutes).toBeUndefined();
    act(() => change({ notification_channel: 'chat', expires_after_minutes: 60 }));
    expect(saved.expires_after_minutes).toBe(60);
  });

  describe('with an arrow for every answer', () => {
    const RUNS_ON = /Without an answer in time the next step still runs/;
    const supervisor = { id: 's', node_type: 'supervisor', name: 'Boss' } as never;

    it('warns that the next step runs, and can be saved', async () => {
      await showSettings({ expires_after_minutes: 60 }, { hasPlainArrow: true });
      expect(amount()).toHaveAccessibleDescription(RUNS_ON);
      expect(amount()).toHaveAccessibleDescription(/Use Approved and Rejected arrows/);
      expect(amount()).toBeValid();
      expect(save()).toBeEnabled();
    });

    it('advises no arrows that a supervisor cannot use', async () => {
      await showSettings({ expires_after_minutes: 60 }, { hasPlainArrow: true, workflowNodes: [supervisor] });
      expect(amount()).toHaveAccessibleDescription(RUNS_ON);
      expect(amount()).not.toHaveAccessibleDescription(/Approved and Rejected arrows/);
    });

    it.each([
      ['there is no period', {}, true], ['the period is invalid', { expires_after_minutes: 0 }, true],
      ['the arrows have conditions', { expires_after_minutes: 60 }, false],
    ])('does not warn when %s', async (_when, config, hasPlainArrow) => {
      await showSettings(config, { hasPlainArrow });
      expect(screen.queryByText(RUNS_ON)).not.toBeInTheDocument();
    });
  });

  it('is not offered for the approval of a tool', () => {
    render(<SkillApprovalModal open onClose={vi.fn()} toolName="Mail" value={{ enabled: true }} onChange={vi.fn()} />);
    expect(screen.getByLabelText('Notification Channel')).toBeInTheDocument();
    expect(screen.queryByLabelText('Expires after')).not.toBeInTheDocument();
  });
});
