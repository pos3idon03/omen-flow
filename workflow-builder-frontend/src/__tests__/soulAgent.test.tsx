import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import * as settingsApi from '../api/settings';
import * as llmApi from '../api/llm';
import SettingsPage from '../pages/SettingsPage';
import { useLLMStore } from '../stores/llmStore';
import { useSettingsStore } from '../stores/settingsStore';
import { useTemplateStore } from '../stores/templateStore';
import { useUIStore } from '../stores/uiStore';
import type { SoulDraft, SoulFields, SystemSettingsResponse } from '../types/settings';
import { asRole } from './asRole';

vi.mock('../api/settings');
vi.mock('../api/llm');
vi.mock('../components/settings/AccountSecurity', () => ({ default: () => null }));

const EMPTY: SoulFields = {
  soul_north_star: '', soul_entity_profile: '', soul_voice_tone_style: '', soul_operational_logic: '', soul_cultural_values: '',
};
const STAR = '1. North Star (Vision & Mission)';
const PROFILE = '2. Entity Profile';
const VOICE = '3. Voice, Tone, and Style';
const MODELS = [{ id: 'm', vendor_name: 'v', name: 'one', type: 'read_only' }, { id: 'n', vendor_name: 'v', name: 'two', type: 'read_only' }];

let saved: Record<string, unknown>;
const button = (name: string | RegExp) => screen.getByRole('button', { name });
const field = (name: string) => screen.getByLabelText(name, { selector: 'textarea' });
const panel = () => screen.getByRole('complementary', { name: 'Soul Agent' });
const box = () => screen.getByRole('textbox', { name: 'Message to the Soul Agent' });
const tick = (name: string) => within(panel()).getByRole('checkbox', { name });
const asked = (nth: number) => vi.mocked(settingsApi.draftSoul).mock.calls[nth];
const answers = (say: string, fields: SoulDraft['fields'] = null) => vi.mocked(settingsApi.draftSoul).mockResolvedValueOnce({ say, fields });
const say = async (text: string) => {
  await userEvent.type(box(), `${text}{Enter}`);
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument());
};
const change = async (name: string, text: string) => {
  await userEvent.clear(field(name));
  await userEvent.type(field(name), text);
};

async function open(texts: Partial<SoulFields> = {}) {
  saved = { ...EMPTY, ...texts, primary_llm_config_id: 'm' };
  render(<MemoryRouter><SettingsPage /></MemoryRouter>);
  await screen.findByRole('heading', { name: 'SOUL Description' });
  await waitFor(() => expect(field(STAR)).toHaveValue(texts.soul_north_star ?? ''));
  await userEvent.click(await screen.findByRole('button', { name: 'Fill with AI' }));
}

beforeEach(() => {
  vi.resetAllMocks();
  asRole('Builder');
  Element.prototype.scrollIntoView = vi.fn();
  useUIStore.setState({ toasts: [] });
  useSettingsStore.setState({ settings: null, loading: false, error: null });
  useLLMStore.setState({ configs: MODELS as never, loaded: true, fetchConfigs: vi.fn() });
  useTemplateStore.setState({ templates: [], fetchTemplates: vi.fn() });
  vi.mocked(llmApi.testLLMConnection).mockResolvedValue({} as never);
  vi.mocked(settingsApi.getSettings).mockImplementation(async () => saved as unknown as SystemSettingsResponse);
  vi.mocked(settingsApi.updateSettings).mockImplementation(async (req) => {
    saved = { ...saved, ...req };
    return saved as unknown as SystemSettingsResponse;
  });
});

describe('"Fill with AI" for the SOUL description', () => {
  it('opens the Soul Agent, which speaks first without a request, and gives the focus back', async () => {
    await open();
    expect(panel()).toHaveTextContent(/What does your company do/);
    expect(panel()).toHaveTextContent('This conversation is not stored. It is gone when you leave this page.');
    expect(box()).toHaveFocus();
    expect(settingsApi.draftSoul).not.toHaveBeenCalled();
    await userEvent.click(button('Close Soul Agent'));
    expect(screen.queryByRole('complementary', { name: 'Soul Agent' })).not.toBeInTheDocument();
    expect(button('Fill with AI')).toHaveFocus();
  });

  it('speaks of the text that is there', async () => {
    await open({ soul_north_star: 'Be kind' });
    expect(panel()).toHaveTextContent(/fill in what is missing, or change what is there/);
  });

  it('is not there for a Viewer', async () => {
    asRole('Viewer');
    saved = EMPTY;
    render(<MemoryRouter><SettingsPage /></MemoryRouter>);
    await screen.findByLabelText(STAR);
    expect(screen.queryByRole('button', { name: 'Fill with AI' })).not.toBeInTheDocument();
  });

  it('sends only what was said, with the texts in the form as they are now', async () => {
    await open({ soul_north_star: 'Be kind' });
    await userEvent.type(field(PROFILE), 'Not saved');
    answers('Who are your customers?');
    await say('We bake bread');
    answers('Thank you.');
    await say('Everybody');
    expect(asked(1)[0]).toEqual({
      messages: [
        { role: 'user', content: 'We bake bread' }, { role: 'assistant', content: 'Who are your customers?' }, { role: 'user', content: 'Everybody' },
      ],
      fields: { ...EMPTY, soul_north_star: 'Be kind', soul_entity_profile: 'Not saved' },
      proposed: {},
    });
    await userEvent.click(button('Close Soul Agent'));
    await userEvent.click(button('Fill with AI'));
    expect(panel()).toHaveTextContent('Who are your customers?');
  });

  it('sends at most the newest 40, beginning with one of the person', async () => {
    await open();
    vi.mocked(settingsApi.draftSoul).mockResolvedValue({ say: 'And?', fields: null });
    for (let n = 1; n <= 21; n++) await say(`m${n}`);
    const { messages } = asked(20)[0];
    expect(messages).toHaveLength(39);
    expect(messages[0]).toEqual({ role: 'user', content: 'm2' });
  });

  it('keeps a message that is too long in the box, and says so', async () => {
    await open();
    await userEvent.click(box());
    await userEvent.paste('x'.repeat(4001));
    await userEvent.keyboard('{Enter}');
    expect(within(panel()).getByRole('alert')).toHaveTextContent('A message may have up to 4,000 characters. This one has 4,001.');
    expect(settingsApi.draftSoul).not.toHaveBeenCalled();
  });

  it('sends an answer back in at most 4,000 characters, with its note', async () => {
    await open();
    answers('x'.repeat(4000), { soul_north_star: 'Bread' });
    await say('We bake bread');
    answers('Yes?');
    await say('More');
    const { content } = asked(1)[0].messages[1];
    expect(content).toHaveLength(4000);
    expect(content).toMatch(/x\n\n\(I proposed new texts for: .*None is approved yet\.\)$/);
  });

  it('shows the real address of a link, and characters that cannot be seen', async () => {
    await open();
    answers('See [your bank](https://evil.example/) and pay\u200Bpal.');
    await say('A pasted text');
    expect(within(panel()).getByRole('link')).toHaveTextContent('your bank (https://evil.example/)');
    expect(panel().textContent).not.toContain('pay\u200Bpal');
  });

  it('ends its request when the page is left', async () => {
    saved = EMPTY;
    const page = render(<MemoryRouter><SettingsPage /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: 'Fill with AI' }));
    vi.mocked(settingsApi.draftSoul).mockReturnValue(new Promise(() => {}));
    await userEvent.type(box(), 'We bake bread{Enter}');
    expect(asked(0)[1].aborted).toBe(false);
    page.unmount();
    expect(asked(0)[1].aborted).toBe(true);
  });

  it('gives a message back when there was no answer, and can send it again', async () => {
    await open();
    vi.mocked(settingsApi.draftSoul).mockRejectedValueOnce(new Error('No primary model is set.'));
    await say('We bake bread');
    expect(within(panel()).getByRole('alert')).toHaveTextContent('No primary model is set.');
    expect(box()).toHaveValue('We bake bread');
    answers('Good.');
    await userEvent.click(button('Send'));
    expect(await screen.findByText('Good.')).toBeInTheDocument();
    expect(asked(1)[0].messages).toEqual([{ role: 'user', content: 'We bake bread' }]);
    expect(within(panel()).queryByRole('alert')).not.toBeInTheDocument();
  });

  it('can be stopped while it thinks', async () => {
    await open();
    vi.mocked(settingsApi.draftSoul).mockReturnValue(new Promise(() => {}));
    await userEvent.type(box(), 'We bake bread{Enter}');
    expect(box()).toBeDisabled();
    await userEvent.click(button('Stop'));
    expect(asked(0)[1].aborted).toBe(true);
    expect(box()).toHaveValue('We bake bread');
    expect(button('Send')).toHaveFocus();
  });
});

describe('a proposal of the Soul Agent', () => {
  const PROPOSAL = { soul_north_star: 'Bread for all', soul_entity_profile: 'A bakery' };

  it('shows the old and the new text, and saves only what is ticked; nothing else on the page is lost', async () => {
    await open({ soul_north_star: 'Be kind' });
    await userEvent.type(field(VOICE), 'Not saved');
    await userEvent.selectOptions(screen.getByLabelText('Primary LLM'), 'n');
    answers('Here are two texts.', PROPOSAL);
    await say('We bake bread');
    expect(settingsApi.updateSettings).not.toHaveBeenCalled();
    expect(field(STAR)).toHaveValue('Be kind');
    expect(within(panel()).getAllByRole('region', { name: 'Before' })[0]).toHaveTextContent('Be kind');
    expect(within(panel()).getAllByRole('region', { name: 'New' })[1]).toHaveTextContent('A bakery');
    await userEvent.click(tick(STAR));
    await userEvent.click(button('Approve and save (1)'));

    await waitFor(() => expect(field(PROFILE)).toHaveValue('A bakery'));
    expect(settingsApi.updateSettings).toHaveBeenCalledWith({ soul_entity_profile: 'A bakery' });
    expect(field(STAR)).toHaveValue('Be kind');
    expect(field(VOICE)).toHaveValue('Not saved');
    expect(screen.getByLabelText('Primary LLM')).toHaveValue('n');
    // The chat says it, and reads it aloud.
    expect(useUIStore.getState().toasts).toEqual([]);
    expect(within(panel()).getByText('Saved: 2. Entity Profile.', { selector: '[role=status]' })).toBeInTheDocument();
    expect(within(panel()).queryByRole('checkbox', { name: PROFILE })).not.toBeInTheDocument();
    expect(button('Approve and save (0)')).toBeDisabled();
    expect(box()).toHaveFocus();

    const before = within(panel()).getByText('Text before').closest('details')!;
    expect(before).not.toHaveAttribute('open');
    expect(before).toHaveTextContent('Empty');

    // The sentence of the page is not said by the agent.
    answers('Yes?');
    await say('More');
    expect(JSON.stringify(asked(1)[0].messages)).not.toContain('Saved:');
    expect(asked(1)[0].messages[1].content).toMatch(/\(I proposed new texts for: 1\..*, 2\. Entity Profile\. Approved: 2\. Entity Profile\.\)$/);
    expect(asked(1)[0].proposed).toEqual({});
    expect(asked(1)[0].fields).toMatchObject({ soul_entity_profile: 'A bakery', soul_voice_tone_style: 'Not saved' });
  });

  it('writes the approved text into the form also when it is the one that was saved before', async () => {
    await open({ soul_north_star: 'Be kind' });
    await change(STAR, 'Typed');
    answers('As it was.', { soul_north_star: 'Be kind' });
    await say('Take the old one');
    await userEvent.click(button('Approve and save (1)'));
    await waitFor(() => expect(field(STAR)).toHaveValue('Be kind'));
  });

  it('can be changed before it is approved: the agent gets what still waits, and the rest of it stays', async () => {
    await open();
    answers('Here are two texts.', PROPOSAL);
    await say('We bake bread');
    await userEvent.click(tick(STAR));
    answers('Shorter.', { soul_entity_profile: 'Bakery' });
    await say('Make the second one shorter');
    // What the person has unticked is not waiting for the agent.
    expect(asked(1)[0]).toMatchObject({ fields: EMPTY, proposed: { soul_entity_profile: 'A bakery' } });
    expect(asked(1)[0].proposed).not.toHaveProperty('soul_north_star');
    expect(asked(1)[0].messages[1].content).toBe(
      `Here are two texts.\n\n(I proposed new texts for: ${STAR}, ${PROFILE}. None is approved yet.)`,
    );
    expect(box()).toHaveFocus();
    // One proposal can be approved, with both sections, and what was left out is still left out.
    expect(screen.getAllByRole('button', { name: /^Approve and save/ })).toHaveLength(1);
    expect(within(panel()).getByText('A newer proposal takes the place of this one.')).toBeInTheDocument();
    expect(tick(STAR)).not.toBeChecked();
    await userEvent.click(tick(STAR));
    await userEvent.click(button('Approve and save (2)'));
    await waitFor(() => expect(settingsApi.updateSettings).toHaveBeenCalledWith({ soul_north_star: 'Bread for all', soul_entity_profile: 'Bakery' }));
  });

  it('stays when only a question follows', async () => {
    await open();
    answers('Here.', PROPOSAL);
    await say('We bake bread');
    answers('What do you mean?');
    await say('Hm');
    expect(button('Approve and save (2)')).toBeEnabled();
  });

  it('marks a section that was changed in the form since, whose text then counts for the next answer', async () => {
    await open();
    answers('Here.', PROPOSAL);
    await say('We bake bread');
    expect(screen.queryByText(/You changed this section/)).not.toBeInTheDocument();
    await userEvent.type(field(STAR), 'My own');
    expect(screen.getAllByText('You changed this section in the form after this proposal. Approving replaces your text.')).toHaveLength(1);
    expect(within(panel()).getAllByRole('region', { name: 'Before' })[0]).toHaveTextContent('My own');
    answers('Shorter.', { soul_entity_profile: 'Bakery' });
    await say('Shorter');
    expect(asked(1)[0]).toMatchObject({ fields: { ...EMPTY, soul_north_star: 'My own' }, proposed: { soul_entity_profile: 'A bakery' } });
    expect(asked(1)[0].proposed).not.toHaveProperty('soul_north_star');
    expect(within(panel()).queryByRole('checkbox', { name: STAR })).not.toBeInTheDocument();
    expect(button('Approve and save (1)')).toBeInTheDocument();
  });

  it('stays with the reason when it cannot be saved', async () => {
    await open();
    answers('Here.', PROPOSAL);
    await say('We bake bread');
    vi.mocked(settingsApi.updateSettings).mockRejectedValueOnce(new Error('The database does not answer.'));
    await userEvent.click(button('Approve and save (2)'));
    expect(await within(panel()).findByRole('alert')).toHaveTextContent('The database does not answer.');
    expect(field(STAR)).toHaveValue('');
    expect(panel()).not.toHaveTextContent('Saved:');
    answers('What else?');
    await say('Hm');
    expect(within(panel()).queryByRole('alert')).not.toBeInTheDocument();
    await userEvent.click(button('Approve and save (2)'));
    await waitFor(() => expect(field(STAR)).toHaveValue('Bread for all'));
    expect(within(panel()).queryByRole('button', { name: /^Approve/ })).not.toBeInTheDocument();
    expect(box()).toHaveFocus();
  });

  it('is saved before another message is sent', async () => {
    await open();
    answers('Here.', PROPOSAL);
    await say('We bake bread');
    let finish!: () => void;
    vi.mocked(settingsApi.updateSettings).mockReturnValue(new Promise((resolve) => { finish = () => resolve(PROPOSAL as never); }));
    await userEvent.click(button('Approve and save (2)'));
    await userEvent.type(box(), 'More{Enter}');
    expect(settingsApi.draftSoul).toHaveBeenCalledTimes(1);
    expect(box()).toHaveValue('More');
    await userEvent.click(button('Saving...'));
    expect(settingsApi.updateSettings).toHaveBeenCalledTimes(1);
    await act(async () => finish());
    expect(panel()).toHaveTextContent('Saved: 1. North Star');
  });

  it('ticks a section again when the agent writes a new text for it', async () => {
    await open();
    answers('Here.', PROPOSAL);
    await say('We bake bread');
    await userEvent.click(tick(STAR));
    answers('Another one.', { soul_north_star: 'Bread each day' });
    await say('Another vision');
    expect(tick(STAR)).toBeChecked();
    expect(button('Approve and save (2)')).toBeEnabled();
  });

  it('cannot be approved while the agent writes', async () => {
    await open();
    answers('Here.', PROPOSAL);
    await say('We bake bread');
    vi.mocked(settingsApi.draftSoul).mockReturnValue(new Promise(() => {}));
    await userEvent.type(box(), 'Shorter{Enter}');
    expect(button('Approve and save (2)')).toBeDisabled();
  });

  it('keeps the text that it replaced, also when a newer one follows', async () => {
    await open({ soul_north_star: 'Be kind' });
    answers('Here.', PROPOSAL);
    await say('We bake bread');
    await userEvent.type(field(STAR), ' always');
    await userEvent.click(button('Approve and save (2)'));
    await waitFor(() => expect(field(STAR)).toHaveValue('Bread for all'));
    answers('Another.', { soul_voice_tone_style: 'Warm' });
    await say('And the tone');
    const before = within(panel()).getAllByText('Text before').map((one) => one.closest('details')!.textContent);
    expect(before).toEqual(['Text beforeBe kind always', 'Text beforeEmpty']);
  });

  it('leaves alone what is typed while it is saved, and what another Builder has saved', async () => {
    await open();
    await userEvent.type(field(VOICE), 'Mine');
    answers('Here.', PROPOSAL);
    await say('We bake bread');
    let finish!: () => void;
    vi.mocked(settingsApi.updateSettings).mockReturnValue(new Promise((resolve) => {
      finish = () => resolve({ ...saved, ...PROPOSAL, soul_voice_tone_style: 'Theirs', soul_cultural_values: 'Theirs' } as never);
    }));
    await userEvent.click(button('Approve and save (2)'));
    await userEvent.type(field(STAR), 'Typed since');
    await act(async () => finish());
    expect(field(STAR)).toHaveValue('Typed since');
    expect(field(PROFILE)).toHaveValue('A bakery');
    expect(field(VOICE)).toHaveValue('Mine');
    expect(field('5. Cultural Context & Values')).toHaveValue('Theirs');
  });

  it('says how long a text is that has to be scrolled', async () => {
    await open();
    answers('Here.', { soul_north_star: 'word '.repeat(300), soul_entity_profile: 'A bakery' });
    await say('We bake bread');
    expect(within(panel()).getAllByText(/Scroll to read all of it/).map((note) => note.textContent)).toEqual(['1500 characters. Scroll to read all of it.']);
  });

  it('is gone when the agent goes back to the text of the form', async () => {
    await open({ soul_north_star: 'Be kind' });
    answers('Here.', { soul_north_star: 'Bread' });
    await say('We bake bread');
    answers('As before.', { soul_north_star: 'Be kind' });
    await say('No, as before');
    expect(within(panel()).queryByRole('button', { name: /^Approve/ })).not.toBeInTheDocument();
  });
});

describe('the settings', () => {
  const models = async (name: string, to: string) => userEvent.selectOptions(screen.getByLabelText(name), to);
  const save = async (what: 'SOUL Description' | 'LLM Preferences') => userEvent.click(button(`Save ${what}`));

  it('are not shown and not saved when they could not be loaded, and can be loaded again', async () => {
    vi.mocked(settingsApi.getSettings).mockRejectedValueOnce(new Error('offline'));
    saved = { ...EMPTY, soul_north_star: 'Be kind' };
    render(<MemoryRouter><SettingsPage /></MemoryRouter>);
    expect(await screen.findByRole('alert')).toHaveTextContent('The settings could not be loaded: offline');
    expect(screen.queryByLabelText(STAR)).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Primary LLM')).not.toBeInTheDocument();
    for (const name of [/^Save/, 'Fill with AI']) expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    await userEvent.click(button('Try again'));
    expect(await screen.findByLabelText(STAR, { selector: 'textarea' })).toHaveValue('Be kind');
    expect(button('Fill with AI')).toBeInTheDocument();
  });

  it('show the saved model from the first moment, and not that none is configured', async () => {
    const shown: string[] = [];
    const observer = new MutationObserver(() => {
      const model = screen.queryByLabelText<HTMLSelectElement>('Primary LLM');
      if (model) shown.push(model.value);
    });
    observer.observe(document.body, { childList: true, subtree: true });
    await open();
    observer.disconnect();
    expect(new Set(shown)).toEqual(new Set(['m']));
  });

  it('send only the sections that were changed here, also an emptied one', async () => {
    await open({ soul_north_star: 'Be kind', soul_entity_profile: 'A bakery' });
    saved = { ...saved, soul_entity_profile: 'Of another Builder' };
    await userEvent.clear(field(STAR));
    await save('SOUL Description');
    await waitFor(() => expect(field(PROFILE)).toHaveValue('Of another Builder'));
    expect(settingsApi.updateSettings).toHaveBeenCalledWith({ soul_north_star: '' });
    expect(field(STAR)).toHaveValue('');
    expect(useUIStore.getState().toasts.map((toast) => toast.message)).toEqual(['SOUL description saved']);
  });

  it('keep what is typed while they are saved', async () => {
    await open();
    let finish!: () => void;
    vi.mocked(settingsApi.updateSettings).mockReturnValue(new Promise((resolve) => {
      finish = () => resolve({ ...saved, soul_north_star: 'One' } as never);
    }));
    await userEvent.type(field(STAR), 'One');
    await save('SOUL Description');
    await userEvent.type(field(STAR), ' two');
    await userEvent.type(field(VOICE), 'Three');
    await act(async () => finish());
    expect(field(STAR)).toHaveValue('One two');
    expect(field(VOICE)).toHaveValue('Three');
  });

  it('save that a model is not configured, and only what was changed of the models', async () => {
    await open();
    await userEvent.type(field(STAR), 'Typed');
    await models('Primary LLM', '__none__');
    await save('LLM Preferences');
    expect(settingsApi.updateSettings).toHaveBeenCalledWith({ primary_llm_config_id: null });
    expect(saved.primary_llm_config_id).toBeNull();
    expect(screen.getByLabelText('Primary LLM')).toHaveValue('__none__');
    expect(field(STAR)).toHaveValue('Typed');
  });

  it('show the saved threshold again when it was emptied', async () => {
    await open();
    await userEvent.clear(screen.getByLabelText(/Confidence threshold/));
    await models('Secondary LLM', 'n');
    await save('LLM Preferences');
    expect(settingsApi.updateSettings).toHaveBeenCalledWith({ secondary_llm_config_id: 'n' });
    expect(screen.getByLabelText(/Confidence threshold/)).toHaveValue(0.6);
  });
});
