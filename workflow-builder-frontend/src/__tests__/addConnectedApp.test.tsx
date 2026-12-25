import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ConnectedAppsPage from '../pages/ConnectedAppsPage';
import {
  getAppOffer, listAvailableApps, listConnectedApps, turnOnApp, type AppOffer, type AvailableApp, type ConnectedApp,
} from '../api/connectedApps';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';

vi.mock('../api/connectedApps', () => ({
  listConnectedApps: vi.fn(), sayLogs: vi.fn(), turnOnApp: vi.fn(), turnOffApp: vi.fn(),
  listAvailableApps: vi.fn(), getAppOffer: vi.fn(), getAppScopes: vi.fn(), saveAppScopes: vi.fn(),
}));

const appOf = (toolkit: string, name: string): AvailableApp => ({ toolkit, name, description: `About ${name}`, actions_count: 3 });
const NOTION = appOf('notion', 'Notion');
const OFFER: AppOffer = {
  toolkit: 'notion', name: 'Notion', description: 'Notes', scopes: ['read'],
  actions: [
    { slug: 'NOTION_CREATE_PAGE', label: 'Make a page', description: 'Writes <b>text</b>', kind: 'always_asks', chosen: false },
    { slug: 'NOTION_FETCH', label: 'Fetch data', description: 'Looks up rows', kind: 'reads', chosen: true },
  ],
};
const many = (length: number, chosen: number): AppOffer => ({
  ...OFFER,
  actions: Array.from({ length }, (_, i) => ({
    slug: `ACTION_${i}`, label: `Action ${i}`, description: `Number ${i}`, kind: 'reads' as const, chosen: i < chosen,
  })),
});
const ADDED: ConnectedApp = {
  toolkit: 'notion', name: 'Notion', description: 'Notes', enabled: true, added: true, connected_people: 2,
  actions: [{ slug: 'NOTION_FETCH', label: 'Fetch data', kind: 'reads', chosen: true }],
};

const show = async (apps: ConnectedApp[] = []) => {
  vi.mocked(listConnectedApps).mockResolvedValue({
    available: true, region: 'us', verifier_address: 'https://chat.example/oauth/callback',
    logs: 'kept', logs_by: 'ana', logs_at: null, checked: true, apps,
  });
  render(<MemoryRouter><ConnectedAppsPage /></MemoryRouter>);
  await userEvent.click(await screen.findByRole('button', { name: apps.length ? 'Actions of Notion' : 'Add app' }));
  return within(screen.getByRole('dialog'));
};
const pick = async () => {
  const dialog = await show();
  await userEvent.click(await dialog.findByRole('button', { name: 'Choose Notion' }));
  return dialog;
};
/** An answer that comes when the test says so. */
const later = <T,>() => {
  let answer!: (value: T) => void;
  const promise = new Promise<T>((resolve) => { answer = resolve; });
  return { promise, answer };
};

beforeEach(() => {
  vi.resetAllMocks();
  asRole('Admin');
  useUIStore.setState({ toasts: [] });
  vi.mocked(listAvailableApps).mockResolvedValue([NOTION]);
  vi.mocked(getAppOffer).mockResolvedValue(OFFER);
});

describe('adding a connected app', () => {
  it('goes from the search to an app that is on, and the focus goes in and back', async () => {
    const dialog = await show();
    const search = dialog.getByRole('searchbox', { name: 'Search for an app' });
    expect(search).toHaveFocus();
    expect(await dialog.findByText('1 app found.', { selector: '[role=status] *' })).toBeInTheDocument();
    await userEvent.click(dialog.getByRole('button', { name: 'Choose Notion' }));

    expect(screen.getByRole('dialog', { name: 'Add Notion' })).toHaveFocus();
    expect(await dialog.findByText(/Nobody of us has checked this app/)).toBeInTheDocument();
    expect(dialog.getByText(/slower and more expensive\. Choose only what you need/)).toBeInTheDocument();
    expect(dialog.getByRole('checkbox', { name: 'Fetch data Only reads' })).toBeChecked();
    const create = dialog.getByRole('checkbox', { name: 'Make a page Always asks first' });
    expect(create).toHaveAccessibleDescription('Writes <b>text</b>');
    await userEvent.click(create);
    expect(dialog.getByText('2 of 30 chosen')).toBeInTheDocument();
    await userEvent.click(dialog.getByRole('button', { name: 'Turn on' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(turnOnApp).toHaveBeenCalledWith('notion', ['NOTION_FETCH', 'NOTION_CREATE_PAGE'], undefined);
    expect(listConnectedApps).toHaveBeenCalledTimes(2);
    expect(useUIStore.getState().toasts[0].message).toBe('Notion is on.');
    expect(screen.getByRole('button', { name: 'Add app' })).toHaveFocus();
  });

  it('never shows the answer to an older search', async () => {
    const old = later<AvailableApp[]>();
    const dialog = await show();
    await dialog.findByText('Notion');
    vi.mocked(listAvailableApps).mockImplementation((term) => (term === 'a' ? old.promise : Promise.resolve([appOf('asana', 'Asana')])));
    await userEvent.type(dialog.getByRole('searchbox'), 'a');
    await waitFor(() => expect(listAvailableApps).toHaveBeenLastCalledWith('a', expect.anything()));
    await userEvent.type(dialog.getByRole('searchbox'), 'sana');
    expect(await dialog.findByText('Asana')).toBeInTheDocument();
    await act(async () => old.answer([appOf('airtable', 'Airtable')]));
    expect(dialog.queryByText('Airtable')).not.toBeInTheDocument();
    expect(dialog.getByText('Asana')).toBeInTheDocument();
    // One request per pause, not one per letter.
    expect(listAvailableApps).toHaveBeenCalledTimes(3);
  });

  it('says when nothing is found, and when there are more than it shows', async () => {
    const dialog = await show();
    vi.mocked(listAvailableApps).mockResolvedValueOnce([]);
    await userEvent.type(dialog.getByRole('searchbox'), 'zzz');
    expect(await dialog.findByText('No app found for "zzz".')).toBeInTheDocument();
    vi.mocked(listAvailableApps).mockResolvedValue(Array.from({ length: 50 }, (_, i) => appOf(`a${i}`, `App ${i}`)));
    await userEvent.clear(dialog.getByRole('searchbox'));
    expect(await dialog.findByText(/The first 50 apps are shown/)).toBeInTheDocument();
  });

  it('offers to try again when Composio is away, in both steps, and keeps the focus in the window', async () => {
    vi.mocked(listAvailableApps).mockRejectedValueOnce(new Error('Composio is away'));
    vi.mocked(getAppOffer).mockRejectedValueOnce(new Error('Still away'));
    const dialog = await show();
    expect(await dialog.findByRole('alert')).toHaveTextContent('Composio is away');
    await userEvent.click(dialog.getByRole('button', { name: 'Try again' }));
    expect(screen.getByRole('dialog')).toHaveFocus();
    await userEvent.click(await dialog.findByRole('button', { name: 'Choose Notion' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent('Still away');
    await userEvent.click(dialog.getByRole('button', { name: 'Try again' }));
    expect(await dialog.findByRole('checkbox', { name: /Fetch data/ })).toBeInTheDocument();
  });

  it('keeps the choice and the rights when it cannot be saved', async () => {
    vi.mocked(turnOnApp).mockRejectedValue(new Error('Choose fewer actions'));
    const dialog = await pick();
    await userEvent.click(await dialog.findByRole('checkbox', { name: /Make a page/ }));
    await userEvent.type(dialog.getByRole('textbox', { name: /Rights/ }), '\nwrite');
    await userEvent.click(dialog.getByRole('button', { name: 'Turn on' }));
    expect(await dialog.findByText('Choose fewer actions')).toBeInTheDocument();
    expect(turnOnApp).toHaveBeenCalledWith('notion', ['NOTION_FETCH', 'NOTION_CREATE_PAGE'], ['read', 'write']);
    expect(dialog.getByRole('checkbox', { name: /Make a page/ })).toBeChecked();
    expect(dialog.getByRole('textbox', { name: /Rights/ })).toHaveValue('read\nwrite');
    expect(dialog.getByRole('button', { name: 'Turn on' })).toBeEnabled();
  });

  it('shows what is on now when the actions were saved but not the rights, and stays open', async () => {
    vi.mocked(turnOnApp).mockRejectedValue(new Error('The actions are saved. The rights are not.'));
    const dialog = await pick();
    await userEvent.type(await dialog.findByRole('textbox', { name: /Rights/ }), '\nwrite');
    vi.mocked(listConnectedApps).mockResolvedValue({ ...await vi.mocked(listConnectedApps).mock.results[0].value, apps: [ADDED] });
    await userEvent.click(dialog.getByRole('button', { name: 'Turn on' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent('The actions are saved. The rights are not.');
    expect(await screen.findByText('On: 1 action, 2 connected')).toBeInTheDocument();
    expect(screen.getByRole('dialog', { name: 'Add Notion' })).toBeInTheDocument();
    expect(dialog.getByRole('textbox', { name: /Rights/ })).toHaveValue('read\nwrite');
  });

  it('judges only rights that the admin changed', async () => {
    vi.mocked(getAppOffer).mockResolvedValue({ ...OFFER, scopes: Array.from({ length: 61 }, (_, i) => `r${i}`) });
    const dialog = await pick();
    const field = await dialog.findByRole('textbox', { name: /Rights/ });
    expect(dialog.queryByText(/Keep at most/)).not.toBeInTheDocument();
    await userEvent.type(field, '\nx');
    expect(dialog.getByText('Keep at most 60 rights. There are 62.')).toBeInTheDocument();
    expect(dialog.getByRole('button', { name: 'Turn on' })).toBeDisabled();
    await userEvent.type(field, '{Backspace}{Backspace}');
    expect(dialog.queryByText(/Keep at most/)).not.toBeInTheDocument();
    await userEvent.click(dialog.getByRole('button', { name: 'Turn on' }));
    await waitFor(() => expect(turnOnApp).toHaveBeenCalledWith('notion', ['NOTION_FETCH'], undefined));
  });

  it('asks before "Back to the search" throws a choice away', async () => {
    const dialog = await pick();
    await userEvent.click(await dialog.findByRole('checkbox', { name: /Make a page/ }));
    await userEvent.click(dialog.getByRole('button', { name: 'Back to the search' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Keep editing' }));
    expect(dialog.getByRole('checkbox', { name: /Make a page/ })).toBeChecked();
    await userEvent.click(dialog.getByRole('button', { name: 'Back to the search' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Go back without saving' }));
    expect(await dialog.findByRole('searchbox', { name: 'Search for an app' })).toHaveFocus();
  });

  it('wants 1 to 30 actions, and says so', async () => {
    vi.mocked(getAppOffer).mockResolvedValue(many(40, 30));
    const dialog = await pick();
    await userEvent.click(await dialog.findByRole('checkbox', { name: /Action 35 / }));
    expect(dialog.getByText('Too many actions. Remove 1 to save.')).toBeInTheDocument();
    expect(dialog.getByRole('button', { name: 'Turn on' })).toBeDisabled();
    for (const box of dialog.getAllByRole('checkbox', { checked: true })) fireEvent.click(box);
    expect(dialog.getByText('Choose at least one action.')).toBeInTheDocument();
    expect(dialog.getByRole('button', { name: 'Turn on' })).toBeDisabled();
  });

  it('finds an action of 595 by label, slug and description, and keeps what was chosen', async () => {
    const big = many(595, 1);
    big.actions[400] = { slug: 'CRM_LEAD_MERGE', label: 'Join two', description: 'For duplicates', kind: 'always_asks', chosen: false };
    vi.mocked(getAppOffer).mockResolvedValue(big);
    const dialog = await pick();
    const search = await dialog.findByRole('searchbox', { name: 'Search the actions' });
    for (const text of ['join TWO', 'lead merge', 'duplicates']) {
      fireEvent.change(search, { target: { value: text } });
      expect(await dialog.findByText(/^1 of 595 actions are shown/)).toBeInTheDocument();
      expect(dialog.getAllByRole('checkbox')).toHaveLength(1);
    }
    fireEvent.click(dialog.getByRole('checkbox', { name: /Join two/ }));
    fireEvent.change(search, { target: { value: 'nothing like it' } });
    expect(await dialog.findByText('No action found for "nothing like it".')).toBeInTheDocument();
    fireEvent.change(search, { target: { value: '' } });
    await dialog.findByText(/^595 of 595/);
    const boxes = within(dialog.getByRole('list', { name: 'Actions' })).getAllByRole<HTMLInputElement>('checkbox');
    expect(boxes.slice(0, 3).map((box) => box.checked)).toEqual([true, true, false]);
  });

  it('can be closed while it loads, and asks before a choice is lost', async () => {
    const slow = later<AppOffer>();
    vi.mocked(getAppOffer).mockReturnValueOnce(slow.promise);
    const dialog = await pick();
    expect(dialog.getByText(/Reading the actions of Notion/)).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(vi.mocked(getAppOffer).mock.calls[0][1]?.aborted).toBe(true);
    await act(async () => slow.answer(OFFER));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Add app' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Choose Notion' }));
    await userEvent.click(await screen.findByRole('checkbox', { name: /Make a page/ }));
    await userEvent.keyboard('{Escape}');
    expect(await screen.findByRole('dialog', { name: 'Close without saving?' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Keep editing' }));
    expect(screen.getByRole('checkbox', { name: /Make a page/ })).toBeChecked();
  });

  it('a window that was closed while it saved tells the error in a toast, and does not close the next one', async () => {
    let fail!: (err: Error) => void;
    vi.mocked(turnOnApp).mockReturnValueOnce(new Promise((_, reject) => { fail = reject; }));
    const dialog = await pick();
    await userEvent.click(await dialog.findByRole('button', { name: 'Turn on' }));
    expect(dialog.getByRole('button', { name: 'Saving...' })).toBeDisabled();
    await userEvent.click(dialog.getByRole('button', { name: 'Close' }));
    await userEvent.click(screen.getByRole('button', { name: 'Add app' }));
    await act(async () => fail(new Error('Not added')));
    expect(useUIStore.getState().toasts.map((t) => t.message)).toEqual(['Not added']);
    expect(screen.getByRole('dialog', { name: 'Add app' })).toBeInTheDocument();
  });

  it('goes back to the search with what was typed', async () => {
    const dialog = await show();
    await userEvent.type(dialog.getByRole('searchbox'), 'not');
    await userEvent.click(await dialog.findByRole('button', { name: 'Choose Notion' }));
    await userEvent.click(dialog.getByRole('button', { name: 'Back to the search' }));
    expect(dialog.getByRole('searchbox', { name: 'Search for an app' })).toHaveValue('not');
    expect(dialog.getByRole('searchbox')).toHaveFocus();
  });

  it('changes the actions of an added app in the same window, and names one that is gone', async () => {
    const dialog = await show([{ ...ADDED, actions: [...ADDED.actions, { slug: 'NOTION_OLD', label: 'Old', kind: 'reads', chosen: true }] }]);
    expect(screen.getByText('On: 2 actions, 2 connected')).toBeInTheDocument();
    expect(await dialog.findByText(/no longer has these actions: NOTION_OLD/)).toBeInTheDocument();
    expect(dialog.queryByRole('button', { name: 'Back to the search' })).not.toBeInTheDocument();
    await userEvent.click(dialog.getByRole('checkbox', { name: /Make a page/ }));
    await userEvent.click(dialog.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(turnOnApp).toHaveBeenCalledWith('notion', ['NOTION_FETCH', 'NOTION_CREATE_PAGE'], undefined));
    expect(listAvailableApps).not.toHaveBeenCalled();
    await waitFor(() => expect(useUIStore.getState().toasts[0]?.message).toMatch(/Save the schedules of workflows that use Notion again/));
  });
});
