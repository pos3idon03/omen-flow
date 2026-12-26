import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentConfigTabs from '../components/agents/AgentConfigTabs';
import WorkflowNodeConfigTabs from '../components/editor/WorkflowNodeConfigTabs';
import apiClient from '../api/client';
import { usePromptStore } from '../stores/promptStore';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import { linkState } from '../utils/promptLink';
import { asRole } from './asRole';

const texts = (role: string) => ({ role, task: 'T', constraints: 'C', structure: 'S', examples: 'E' });
const [OLD, NEW, OWN] = ['Old', 'New', 'Own'].map(texts);
const LIBRARY = { id: 'p1', name: 'Mail', ...NEW };
const linked = (prompt: object, prompt_base?: object) => ({ prompt_id: 'p1', prompt, prompt_base });

const onSave = vi.fn();
const updatePrompt = vi.fn();
const createPrompt = vi.fn();
let config: Record<string, unknown>;

function Form({ kind, start }: { kind: 'agent' | 'node'; start: Record<string, unknown> }) {
  const [now, setNow] = useState(start);
  config = now;
  const fields = {
    name: 'N', description: '', config: now, onNameChange: vi.fn(), onDescriptionChange: vi.fn(), onConfigChange: setNow, onSave, saving: false,
  };
  return kind === 'agent' ? <AgentConfigTabs {...fields} /> : <WorkflowNodeConfigTabs {...fields} mode="edit" nodeType="agent" />;
}

beforeEach(() => {
  vi.clearAllMocks();
  asRole('Builder');
  vi.spyOn(apiClient, 'get').mockRejectedValue(new Error('offline'));
  useUIStore.setState({ toasts: [] });
  useToolStore.setState({ tools: [], fetchTools: vi.fn().mockResolvedValue(undefined) });
  usePromptStore.setState({ prompts: [LIBRARY], loading: false, error: null, fetchPrompts: vi.fn(), updatePrompt, createPrompt });
});

const button = (name: string) => screen.getByRole('button', { name });
const answer = async (name: string) => userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name }));

describe('how a prompt compares with the library', () => {
  // The same cases as in the test of the server, test_who_uses_the_library.py.
  it.each([
    [linked(NEW, NEW), 'current'], [linked(OLD, OLD), 'behind'], [linked(OWN, NEW), 'changed'], [linked(OWN, OLD), 'behind_and_changed'],
    [linked(NEW, OLD), 'current'], [linked(NEW), 'current'], [linked(OLD), 'differs'], [{ prompt_id: 'p1', prompt_base: NEW }, 'changed'],
    [linked({ ...NEW, role: ' New\n' }, NEW), 'current'], [linked({ ...NEW, examples: undefined }, NEW), 'current'],
  ])('%j is %s', (it, state) => expect(linkState(it, LIBRARY)).toBe(state));
});

describe.each(['agent', 'node'] as const)('the link to the library in the %s form', (kind) => {
  const open = async (start: Record<string, unknown>) => {
    render(<MemoryRouter><Form kind={kind} start={start} /></MemoryRouter>);
    await userEvent.click(button('Prompt'));
  };
  const save = () => userEvent.click(screen.getByRole('button', { name: /^Save(?! to)/ }));

  it('takes the whole prompt with its examples, and keeps which text it was', async () => {
    await open({ prompt: OWN });
    await userEvent.selectOptions(screen.getByLabelText('Prompt of the library'), 'Mail');
    expect(config).toMatchObject(linked(NEW, NEW));
    expect(screen.getByRole('status')).toHaveTextContent('newest');
    await userEvent.selectOptions(screen.getByLabelText('Prompt of the library'), '');
    expect(config).toEqual({ prompt: NEW });
  });

  it('never writes to the library by saving', async () => {
    await open(linked(NEW, NEW));
    await userEvent.type(screen.getByLabelText('Role'), '!');
    expect(screen.getByRole('status')).toHaveTextContent('You changed the text here');
    await save();
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(updatePrompt).not.toHaveBeenCalled();
  });

  it('says that there is a newer version, shows the difference and takes it', async () => {
    await open(linked(OLD, OLD));
    expect(config.prompt).toEqual(OLD);
    await userEvent.click(button('Compare'));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText('Old')).toBeInTheDocument();
    expect(within(dialog).getByText('New')).toBeInTheDocument();
    expect(within(dialog).queryByText('Constraints')).toBeNull(); // the same in both
    await answer('Close');
    await userEvent.click(button('Update'));
    expect(config).toMatchObject(linked(NEW, NEW));
  });

  it('asks before it replaces what was changed here', async () => {
    await open(linked(OWN, OLD));
    await userEvent.click(button('Use library text'));
    await answer('Cancel');
    expect(config.prompt).toEqual(OWN);
    await userEvent.click(button('Use library text'));
    await answer('Replace');
    await waitFor(() => expect(config).toMatchObject(linked(NEW, NEW)));
  });

  it('saves a changed text to the library when asked to, and says when that replaces a newer one', async () => {
    await open(linked(OWN, NEW));
    // Meanwhile somebody else saved another version.
    usePromptStore.setState({ fetchPrompts: vi.fn(async () => usePromptStore.setState({ prompts: [{ ...LIBRARY, role: 'Newer' }] })) });
    await userEvent.click(button('Save to library'));
    expect(await screen.findByText(/It replaces the text that is in the library now/)).toBeInTheDocument();
    await answer('Save to library');
    await waitFor(() => expect(config.prompt_base).toEqual(OWN));
    expect(updatePrompt).toHaveBeenCalledWith('p1', { role: 'Own', task: 'T', constraints: 'C', structure: 'S' });
  });

  it('saves a new prompt to the library with its examples, and the agent with its link', async () => {
    createPrompt.mockResolvedValue({ id: 'p2', name: 'Mine', ...OWN });
    await open({ prompt: OWN });
    await userEvent.click(screen.getByLabelText(/Save to Prompt Library/));
    await userEvent.type(screen.getByLabelText(/^Prompt (Library )?Name$/), 'Mine');
    await save();
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ prompt_id: 'p2', prompt: OWN, prompt_base: OWN })));
    expect(createPrompt).toHaveBeenCalledWith({ name: 'Mine', ...OWN });
  });

  it('keeps the text of a prompt that is no longer in the library, but not before the library was read', async () => {
    usePromptStore.setState({ prompts: [], error: 'offline' });
    await open(linked(OWN, OLD));
    expect(screen.queryByText(/no longer there/)).toBeNull();
    usePromptStore.setState({ error: null });
    await userEvent.click(await screen.findByRole('button', { name: 'Remove link' }));
    expect(config).toEqual({ prompt: OWN });
  });
});
