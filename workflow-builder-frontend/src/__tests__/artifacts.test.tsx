import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import ArtifactPicker from '../components/artifacts/ArtifactPicker';
import ArtifactsSection from '../components/artifacts/ArtifactsSection';
import * as api from '../api/templates';
import { useLLMStore } from '../stores/llmStore';
import { useTemplateStore } from '../stores/templateStore';
import type { Artifact } from '../types/template';
import { normalHex, paletteProblems } from '../utils/artifacts';
import { asRole } from './asRole';

vi.mock('../api/templates');

const artifact = (id: string, category: Artifact['category'], more: Partial<Artifact> = {}): Artifact => ({
  id, name: id, category, file_type: 'png', file_size: 2048, storage_path: 'x', signed_url: `https://files/${id}.png`, description: '', tags: [],
  is_default: false, created_at: '', updated_at: '', colors: [], width: 800, height: 600, ...more,
});
const PALETTE = artifact('Brand', 'palette', {
  file_type: '', file_size: 0, signed_url: '', description: 'For all posts', colors: [{ name: 'Red', hex: '#DC1C2E' }, { name: 'Night', hex: '#101820' }],
});
const ALL = [artifact('House', 'image'), artifact('Old logo', 'logo'), artifact('New logo', 'logo'), PALETTE,
  artifact('Deck', 'presentation', { file_type: 'pptx' })];
const png = new File(['x'], 'garden.png', { type: 'image/png' });

const button = (name: string | RegExp) => screen.getByRole('button', { name });
const dialog = () => screen.getByRole('dialog');
const box = (name: string | RegExp) => screen.getByRole('checkbox', { name });
let last: Record<string, unknown>;
let edit: (config: Record<string, unknown>) => void;

function Holder({ start }: { start: Record<string, unknown> }) {
  const [config, setConfig] = useState(start);
  last = config;
  edit = setConfig;
  return <ArtifactPicker config={config} onConfigChange={setConfig} />;
}
async function pick(start: Record<string, unknown> = {}) {
  render(<Holder start={start} />);
  await screen.findByRole('checkbox', { name: /House/ });
}
const makes = (type: string) => {
  useLLMStore.setState({ configs: [{ id: 'm', vendor_name: 'v', name: 'n', type }] as never, loaded: true, fetchConfigs: vi.fn() });
  return { llm_config: { config_id: 'm' } };
};

beforeEach(() => {
  vi.resetAllMocks();
  asRole('Builder');
  useTemplateStore.setState({ templates: [], loading: false, error: null });
  useLLMStore.setState({ configs: [], loaded: true, fetchConfigs: vi.fn() });
  vi.mocked(api.listTemplates).mockResolvedValue(ALL);
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, blob: async () => png }));
  URL.createObjectURL = vi.fn(() => 'blob:picture');
  URL.revokeObjectURL = vi.fn();
});

describe('a color', () => {
  it.each([['dc1c2e', '#DC1C2E'], ['#abc', '#AABBCC'], [' #101820 ', '#101820'], ['red', 'red']])('%s becomes %s', (typed, hex) => {
    expect(normalHex(typed)).toBe(hex);
  });

  it('needs a name and a code', () => {
    expect(paletteProblems([{ name: '', hex: '#DC1C2E' }, { name: 'Red', hex: 'red' }, { name: 'Red', hex: '#DC1C2E' }])).toEqual([
      'Give this color a name.', 'Write a code like #DC1C2E.', '',
    ]);
  });
});

describe('Templates / Artifacts in Settings', () => {
  const show = async () => {
    render(<ArtifactsSection />);
    await screen.findByText('House');
  };

  it('says what it is for, and shows pictures and colors', async () => {
    await show();
    expect(screen.getByRole('heading', { name: 'Templates / Artifacts' })).toBeInTheDocument();
    expect(screen.getByText(/Upload once, and use it in all agents and workflows/)).toBeInTheDocument();
    await waitFor(() => expect(document.querySelectorAll('img[src="blob:picture"]')).toHaveLength(3));
    expect(document.querySelectorAll('.checkered')).toHaveLength(2); // the logos
    expect(screen.getByText('#DC1C2E')).toBeInTheDocument();
  });

  it('filters by category', async () => {
    await show();
    await userEvent.click(button('Color palettes'));
    expect(button('Color palettes')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('Brand')).toBeInTheDocument();
    expect(screen.queryByText('House')).not.toBeInTheDocument();
    await userEvent.click(button('Newsletters'));
    expect(screen.getByText('Nothing in this category yet.')).toBeInTheDocument();
  });

  it('says what to do when there is nothing, and when it could not be loaded', async () => {
    vi.mocked(api.listTemplates).mockRejectedValueOnce(new Error('offline')).mockResolvedValue([]);
    render(<ArtifactsSection />);
    expect(await screen.findByRole('alert')).toHaveTextContent('offline');
    expect(screen.queryByText(/Nothing here yet/)).not.toBeInTheDocument();
    await userEvent.click(button('Try again'));
    expect(await screen.findByText(/Nothing here yet/)).toBeInTheDocument();
  });

  it('uploads an image with what agents choose it by, and says who can see it', async () => {
    vi.mocked(api.uploadTemplate).mockResolvedValue(artifact('garden', 'image'));
    await show();
    await userEvent.click(button('Upload'));
    expect(dialog()).toHaveTextContent('Everyone who can sign in to the builder can see and use it.');
    expect(within(dialog()).getByLabelText(/^Description/)).toHaveAccessibleDescription(/Agents and planners choose by this text/);
    await userEvent.selectOptions(within(dialog()).getByLabelText('Category'), 'image');
    await userEvent.upload(within(dialog()).getByLabelText('File'), png);
    expect(within(dialog()).getByLabelText('Name')).toHaveValue('garden');
    await userEvent.type(within(dialog()).getByLabelText(/^Description/), 'The garden in May');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Upload' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(api.uploadTemplate).toHaveBeenCalledWith(png, 'garden', 'image', 'The garden in May', []);
    expect(screen.getByText('garden')).toBeInTheDocument();
  });

  it('asks what a file is, because a logo must not go to a provider as an image', async () => {
    await show();
    await userEvent.click(button('Upload'));
    const category = within(dialog()).getByLabelText('Category');
    expect(category).toHaveValue('');
    expect(category).toHaveAccessibleDescription(/Image: the model goes by it\..*Logo: the app puts it on the finished image\./);
    await userEvent.upload(within(dialog()).getByLabelText('File'), png);
    expect(within(dialog()).getByRole('button', { name: 'Upload' })).toBeDisabled();
    await userEvent.selectOptions(category, 'logo');
    expect(within(dialog()).getByLabelText('File')).toHaveAccessibleDescription(
      /A white logo cannot be seen on a light picture: upload one with a colored background for those\./,
    );
    expect(within(dialog()).getByRole('button', { name: 'Upload' })).toBeEnabled();
    await userEvent.selectOptions(category, 'report');
    expect(category).not.toHaveAccessibleDescription();
  });

  it('does not send an image above 10 MB', async () => {
    await show();
    await userEvent.click(button('Upload'));
    const big = new File(['x'], 'big.png', { type: 'image/png' });
    Object.defineProperty(big, 'size', { value: 11 * 1024 * 1024 });
    await userEvent.selectOptions(within(dialog()).getByLabelText('Category'), 'image');
    await userEvent.upload(within(dialog()).getByLabelText('File'), big);
    expect(within(dialog()).getByRole('alert')).toHaveTextContent('An image may have up to 10 MB. This one has 11.0 MB.');
    expect(within(dialog()).getByRole('button', { name: 'Upload' })).toBeDisabled();
  });

  it('makes a palette, and says what is wrong before it is sent', async () => {
    vi.mocked(api.createPalette).mockResolvedValue({ ...PALETTE, id: 'p2', name: 'Spring' });
    await show();
    await userEvent.click(button('New color palette'));
    await userEvent.type(within(dialog()).getByLabelText('Name'), 'Spring');
    await userEvent.type(within(dialog()).getByLabelText('Color 1: name'), 'Red');
    await userEvent.clear(within(dialog()).getByLabelText('Color 1: code'));
    await userEvent.type(within(dialog()).getByLabelText('Color 1: code'), 'dc');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));
    expect(within(dialog()).getByText('Write a code like #DC1C2E.')).toBeInTheDocument();
    expect(within(dialog()).getByLabelText('Color 1: code')).toHaveFocus();
    expect(api.createPalette).not.toHaveBeenCalled();
    await userEvent.type(within(dialog()).getByLabelText('Color 1: code'), '1c2e');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(api.createPalette).toHaveBeenCalledWith({ name: 'Spring', description: '', tags: [], colors: [{ name: 'Red', hex: '#DC1C2E' }] });
  });

  it('has one to twelve colors', async () => {
    await show();
    await userEvent.click(button('New color palette'));
    expect(within(dialog()).getByRole('button', { name: 'Remove color 1' })).toBeDisabled();
    for (let n = 1; n < 12; n++) await userEvent.click(within(dialog()).getByRole('button', { name: 'Add color' }));
    expect(within(dialog()).getByRole('button', { name: 'Add color' })).toBeDisabled();
    expect(within(dialog()).getByLabelText('Color 12: name')).toHaveFocus();
  });

  it('changes a palette, and keeps what was typed when that is refused', async () => {
    vi.mocked(api.updateTemplate).mockRejectedValue(new Error('This name is taken.'));
    await show();
    await userEvent.click(button('Edit Brand'));
    expect(within(dialog()).getByLabelText('Color 2: code')).toHaveValue('#101820');
    await userEvent.type(within(dialog()).getByLabelText('Name'), ' 2');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));
    expect(await within(dialog()).findByRole('alert')).toHaveTextContent('This name is taken.');
    expect(within(dialog()).getByLabelText('Name')).toHaveValue('Brand 2');
    expect(api.updateTemplate).toHaveBeenCalledWith('Brand', { name: 'Brand 2', description: 'For all posts', tags: [], colors: PALETTE.colors });
  });

  it('changes only name, description and tags of a file', async () => {
    vi.mocked(api.updateTemplate).mockResolvedValue(artifact('House', 'image', { name: 'Villa' }));
    await show();
    await userEvent.click(button('Edit House'));
    expect(within(dialog()).queryByLabelText('File')).not.toBeInTheDocument();
    await userEvent.clear(within(dialog()).getByLabelText('Name'));
    await userEvent.type(within(dialog()).getByLabelText('Name'), 'Villa');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Villa')).toBeInTheDocument();
    expect(api.updateTemplate).toHaveBeenCalledWith('House', { name: 'Villa', description: '', tags: [] });
  });

  it('says who uses it before it is deleted', async () => {
    vi.mocked(api.usesOfTemplate).mockResolvedValue({ agents: ['Writer'], workflows: ['House post', 'News'] });
    await show();
    await userEvent.click(button('Delete House'));
    expect(await screen.findByRole('dialog', { name: "Delete 'House'?" })).toHaveTextContent(
      "Used by the agent 'Writer' and by the workflows 'House post', 'News'. They go on without it.",
    );
    expect(api.deleteTemplate).not.toHaveBeenCalled();
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(screen.queryByText('House')).not.toBeInTheDocument());
    expect(api.deleteTemplate).toHaveBeenCalledWith('House');
  });

  it('says so when it cannot be known who uses it', async () => {
    vi.mocked(api.usesOfTemplate).mockRejectedValue(new Error('offline'));
    await show();
    await userEvent.click(button('Delete House'));
    expect(await screen.findByRole('dialog')).toHaveTextContent('It could not be checked which agents and workflows use it.');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Cancel' }));
    expect(api.deleteTemplate).not.toHaveBeenCalled();
  });

  it('can only be read by a Viewer', async () => {
    asRole('Viewer');
    await show();
    for (const name of ['Upload', 'New color palette', /^Edit/, /^Delete/]) expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
  });
});

describe('Templates / Artifacts of an agent', () => {
  it('chooses saved ones, in their groups', async () => {
    await pick({ role: 'kept', template_ids: ['Deck'] });
    expect(screen.getAllByRole('group').map((g) => g.getAttribute('aria-label') ?? g.querySelector('legend')?.textContent)).toEqual(
      ['Images', 'Logos', 'Color palettes', 'Presentations'],
    );
    expect(box(/Deck/)).toBeChecked();
    await userEvent.click(box(/Brand/));
    expect(last).toEqual({ role: 'kept', template_ids: ['Deck', 'Brand'] });
    await userEvent.click(box(/Deck/));
    expect(last.template_ids).toEqual(['Brand']);
  });

  it('has one logo, and says that another took its place', async () => {
    await pick({ template_ids: ['Old logo', 'House'] });
    await userEvent.click(box(/New logo/));
    expect(last.template_ids).toEqual(['House', 'New logo']);
    expect(screen.getByRole('status')).toHaveTextContent("An agent has one logo: 'New logo' takes the place of 'Old logo'.");
  });

  it('can be searched when there are many', async () => {
    await pick();
    expect(screen.queryByPlaceholderText('Search by name, description or tag')).not.toBeInTheDocument();
    act(() => useTemplateStore.setState({ templates: [...ALL, ...['a', 'b', 'c', 'd'].map((id) => artifact(id, 'image', { tags: ['spring'] }))] }));
    await userEvent.type(screen.getByPlaceholderText('Search by name, description or tag'), 'all posts');
    expect(screen.getAllByRole('checkbox')).toHaveLength(1);
    await userEvent.type(screen.getByPlaceholderText('Search by name, description or tag'), 'zz');
    expect(screen.getByText('Nothing fits this search.')).toBeInTheDocument();
  });

  it('saves a new one for everybody and chooses it at once', async () => {
    vi.mocked(api.uploadTemplate).mockResolvedValue(artifact('garden', 'image'));
    await pick({ role: 'typed', template_ids: ['House'] });
    await userEvent.click(button('Upload new'));
    await userEvent.selectOptions(within(dialog()).getByLabelText('Category'), 'image');
    await userEvent.upload(within(dialog()).getByLabelText('File'), png);
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Upload' }));
    await waitFor(() => expect(last).toEqual({ role: 'typed', template_ids: ['House', 'garden'] }));
    expect(box(/garden/)).toBeChecked();
  });

  it('keeps what was changed in the agent while the upload ran', async () => {
    let finish!: (saved: Artifact) => void;
    vi.mocked(api.uploadTemplate).mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    await pick({ role: 'before', template_ids: ['House'] });
    await userEvent.click(button('Upload new'));
    await userEvent.selectOptions(within(dialog()).getByLabelText('Category'), 'image');
    await userEvent.upload(within(dialog()).getByLabelText('File'), png);
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Upload' }));
    act(() => edit({ role: 'after', template_ids: ['House', 'Brand'] }));
    await act(async () => finish(artifact('garden', 'image')));
    expect(last).toEqual({ role: 'after', template_ids: ['House', 'Brand', 'garden'] });
  });

  it('counts a model that is not saved yet as one for images when it has their options', async () => {
    await pick({ llm_config: { llm: { vendor_name: 'v', name: 'new' }, media_options: { resolution: '1K' } } });
    expect(screen.getByText(/^This agent makes images\./)).toBeInTheDocument();
  });

  it('keeps the agent as it is when the upload is refused', async () => {
    vi.mocked(api.uploadTemplate).mockRejectedValue(new Error('This is not an image.'));
    await pick({ role: 'typed' });
    await userEvent.click(button('Upload new'));
    await userEvent.selectOptions(within(dialog()).getByLabelText('Category'), 'image');
    await userEvent.upload(within(dialog()).getByLabelText('File'), png);
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Upload' }));
    expect(await within(dialog()).findByRole('alert')).toHaveTextContent('This is not an image.');
    expect(last).toEqual({ role: 'typed' });
  });

  it('asks where the logo goes only for an agent that makes images', async () => {
    await pick({ ...makes('image_generation'), template_ids: ['Old logo'] });
    expect(screen.getByLabelText('Position of the logo')).toHaveValue('bottom_right');
    expect(screen.getByLabelText('Size of the logo')).toHaveValue('small');
    await userEvent.selectOptions(screen.getByLabelText('Position of the logo'), 'top_left');
    expect(last.logo_placement).toEqual({ position: 'top_left', size: 'small' });
    await userEvent.click(box(/Old logo/));
    expect(screen.queryByLabelText('Position of the logo')).not.toBeInTheDocument();
    expect(last).not.toHaveProperty('logo_placement');
  });

  it.each([
    ['image_generation', /go to the provider of the model as references, if the model takes them.*The app puts the logo onto the finished image/],
    ['video', /One chosen image is the first frame.*A logo is not used/],
    ['read_only', /does not see the images themselves, only their name, size and description/],
  ])('says what happens with them for a model of type %s', async (type, text) => {
    await pick({ ...makes(type), template_ids: ['Old logo'] });
    expect(screen.getByText(text)).toBeInTheDocument();
    if (type !== 'image_generation') expect(screen.queryByLabelText('Position of the logo')).not.toBeInTheDocument();
  });

  it.each(['image_generation', 'video'])('says for a model of type %s that chosen images cost extra, or are held back', async (type) => {
    const guard = { enabled: true, apply_to_input: true, hold_back_images: true };
    await pick({ ...makes(type), template_ids: ['Old logo'], pii_guard_config: { ...guard, enabled: false } });
    const extra = /price shown for the model does not include what the provider asks for the images it goes by/;
    expect(screen.queryByText(extra)).not.toBeInTheDocument();
    await userEvent.click(box(/House/));
    expect(screen.getByText(extra)).toBeInTheDocument();
    cleanup();

    await pick({ ...makes(type), template_ids: ['House'], pii_guard_config: guard });
    expect(screen.getByText(/'Hold back images' is on in the guard for personal data, so the images are not sent to the model\./)).toBeInTheDocument();
    expect(screen.queryByText(extra)).not.toBeInTheDocument();
  });

  it('says nothing of a price for an agent that writes', async () => {
    await pick({ ...makes('read_only'), template_ids: ['House'] });
    expect(screen.queryByText(/price shown/)).not.toBeInTheDocument();
  });

  it('says that a chosen one was deleted, and drops it with the next change', async () => {
    await pick({ template_ids: ['gone', 'House'] });
    expect(await screen.findByText('A chosen artifact is no longer there. Your next change here removes it from the agent.')).toBeInTheDocument();
    expect(last.template_ids).toEqual(['gone', 'House']);
    await userEvent.click(box(/Brand/));
    expect(last.template_ids).toEqual(['House', 'Brand']);
    expect(screen.queryByText(/no longer there/)).not.toBeInTheDocument();
  });

  it('keeps the chosen ones when the list could not be loaded', async () => {
    vi.mocked(api.listTemplates).mockRejectedValue(new Error('offline'));
    useTemplateStore.setState({ templates: [artifact('House', 'image')] });
    await pick({ template_ids: ['Brand'] });
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.queryByText(/no longer there/)).not.toBeInTheDocument();
    await userEvent.click(box(/House/));
    expect(last.template_ids).toEqual(['Brand', 'House']);
  });

  it('can only be read by a Viewer', async () => {
    asRole('Viewer');
    await pick({ ...makes('image_generation'), template_ids: ['Old logo'] });
    for (const own of screen.getAllByRole('checkbox')) expect(own).toBeDisabled();
    expect(screen.getByLabelText('Position of the logo')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Upload new' })).not.toBeInTheDocument();
  });
});
