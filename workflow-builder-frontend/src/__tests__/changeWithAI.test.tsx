import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';
import WorkflowEditorPage from '../pages/WorkflowEditorPage';
import * as api from '../api/workflowPlanner';
import apiClient from '../api/client';
import { followRun } from '../api/runs';
import { useFlowStore } from '../stores/flowStore';
import { useWorkflowStore } from '../stores/workflowStore';
import type { Changes, WorkflowPlannerEvent, WorkflowPlannerRow } from '../types/workflowPlanner';
import type { NodeResponse } from '../types/node';
import { asRole } from './asRole';
import { CHANGES } from './workflowChanges';

vi.mock('../api/workflowPlanner');
vi.mock('../api/runs', () => ({ followRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn() }));
vi.mock('../components/editor/FlowCanvas', () => ({ default: () => <p>The canvas</p> }));

let says: (event: WorkflowPlannerEvent) => void;
let saved: WorkflowPlannerRow[];
const fetchWorkflow = vi.fn();
const writes = [vi.spyOn(apiClient, 'post'), vi.spyOn(apiClient, 'put'), vi.spyOn(apiClient, 'patch'), vi.spyOn(apiClient, 'delete')];

const row = (id: string, content: string, changes?: Changes): WorkflowPlannerRow => ({
  id, role: 'assistant', content, message_type: changes ? 'changes' : 'message', metadata: changes ? { changes } : {},
});
const SAVED = [{ ...row('m-1', 'Shorter, with a picture'), role: 'user' as const }, row('m-2', 'Here is what to change.', CHANGES)];

function show(id = 'wf') {
  const router = createMemoryRouter([
    { path: '/workflows/:id', element: <WorkflowEditorPage /> }, { path: '/workflows/:id/nodes/:nodeId', element: <p>The step</p> },
  ], { initialEntries: [`/workflows/${id}`] });
  return { router, ...render(<RouterProvider router={router} />) };
}
const node = (id: string, name: string, node_type = 'agent') => (
  { id, name, node_type, description: '', config: {}, workflow_id: 'wf', department_id: null }) as NodeResponse;
const press = (name: string | RegExp) => userEvent.click(screen.getByRole('button', { name }));
const box = () => screen.getByRole('textbox', { name: 'What to change' });
const list = () => screen.findByRole('list', { name: 'Changes' });
const items = async () => within(await list()).getAllByRole('listitem');
const answer = (message: WorkflowPlannerRow) => act(async () => says({ type: 'done', message }));
async function open() {
  const view = show();
  await press('Change with AI');
  return view;
}
async function ask(text = 'Shorter') {
  await userEvent.type(box(), `${text}{Enter}`);
  await screen.findByRole('button', { name: 'Stop' });
}
async function withChanges(changes = CHANGES) {
  const view = await open();
  await ask();
  await answer(row('m-2', 'Here is what to change.', changes));
  return view;
}

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  Element.prototype.scrollIntoView = vi.fn();
  asRole('Builder');
  saved = [];
  fetchWorkflow.mockResolvedValue(undefined);
  useFlowStore.setState({ nodes: [], edges: [], selectedNodeId: null });
  useWorkflowStore.setState({
    currentWorkflow: { id: 'wf', name: 'Posts', description: '', nodes: [], edges: [], state_config: null, memory_config: null } as never,
    error: null, fetchWorkflow,
  });
  vi.mocked(api.listWorkflowPlannerConversations).mockResolvedValue({ conversations: [{ id: 'talk-1', title: 'A shorter post' }] });
  vi.mocked(api.getWorkflowPlannerConversation).mockImplementation(async (id) => ({ id, title: '', messages: saved }));
  vi.mocked(api.startWorkflowPlanner).mockResolvedValue({ run_id: 'run-1', conversation_id: 'talk-1' });
  vi.mocked(api.fingerprintOf).mockResolvedValue('as-read');
  vi.mocked(api.copyWithChanges).mockResolvedValue({ workflow_id: 'copy', name: 'Posts (changed)', notes: ['Choose a role in \'Check\'.'] });
  vi.mocked(followRun).mockImplementation((_id, onEvent) => {
    says = onEvent as unknown as typeof says;
    return new AbortController();
  });
});
afterEach(() => {
  // The person makes the changes, not this page.
  for (const write of writes) expect(write).not.toHaveBeenCalled();
});

describe('"Change with AI"', () => {
  it('opens a chat beside the canvas, with examples that send nothing', async () => {
    await open();
    expect(screen.getByText('The canvas')).toBeInTheDocument();
    expect(box()).toHaveFocus();
    expect(api.listWorkflowPlannerConversations).toHaveBeenCalledWith('wf');
    const examples = within(screen.getByRole('complementary', { name: 'Change with AI' })).getAllByRole('button', { name: /\.$/ });
    expect(examples).toHaveLength(3);
    await userEvent.click(examples[0]);
    expect(box()).toHaveValue(examples[0].textContent);
    expect(api.startWorkflowPlanner).not.toHaveBeenCalled();
  });

  it('is for Builders only, also when it was open before', async () => {
    await open();
    cleanup();
    asRole('Viewer');
    show();
    expect(screen.queryByRole('button', { name: 'Change with AI' })).not.toBeInTheDocument();
    expect(screen.queryByRole('complementary', { name: 'Change with AI' })).not.toBeInTheDocument();
  });

  it('asks about this workflow, and shows words as words', async () => {
    await open();
    await ask();
    expect(vi.mocked(api.startWorkflowPlanner).mock.calls).toEqual([['Shorter', null, expect.any(String), 'wf']]);
    await answer(row('m-2', 'How long may it be?'));
    expect(screen.getByText('How long may it be?')).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Changes' })).not.toBeInTheDocument();
    expect(api.fingerprintOf).not.toHaveBeenCalled();
  });

  it('is open with its conversation after a reload, and can be closed', async () => {
    saved = SAVED;
    await open();
    await press('A shorter post');
    await list();
    cleanup();
    show();
    await list();
    await press('Close Change with AI');
    expect(screen.queryByRole('complementary', { name: 'Change with AI' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Change with AI' })).toHaveFocus();
    cleanup();
    show();
    expect(screen.queryByRole('complementary', { name: 'Change with AI' })).not.toBeInTheDocument();
  });

  it('has the other conversations at hand beside an open one', async () => {
    saved = SAVED;
    await open();
    await press('A shorter post');
    await list();
    expect(screen.queryByRole('button', { name: 'New Chat' })).not.toBeInTheDocument();
    await press('Conversations');
    await press('New Chat');
    expect(screen.queryByRole('list', { name: 'Changes' })).not.toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'A shorter post' })).toBeInTheDocument();
  });

  it('keeps what was typed when a step is opened', async () => {
    const { router } = await withChanges();
    saved = SAVED;
    await userEvent.type(box(), 'And in Gre');
    await userEvent.click(within((await items())[7]).getByRole('button', { name: 'Open this step' }));
    await screen.findByText('The step');
    await act(() => router.navigate('/workflows/wf'));
    expect(box()).toHaveValue('And in Gre');
  });

  it('is closed for another workflow', async () => {
    const { router } = await open();
    await act(() => router.navigate('/workflows/other'));
    expect(screen.queryByRole('complementary', { name: 'Change with AI' })).not.toBeInTheDocument();
  });

  it.each([
    [404, 'workflow_not_found', 'This workflow does not exist any more.'],
    [409, 'not_about_this_workflow', 'This conversation is not about this workflow. Please begin a new one.'],
  ])('says why it is refused (%s) and gives the text back', async (status, code, message) => {
    vi.mocked(api.startWorkflowPlanner).mockRejectedValue(Object.assign(new Error(message), { status, code, refused: true }));
    await open();
    await userEvent.type(box(), 'Shorter{Enter}');
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(box()).toHaveValue('Shorter');
  });
});

describe('the list of changes', () => {
  it('says where each is made, in the order in which it can be done', async () => {
    await withChanges();
    expect((await items()).map((own) => within(own).getByRole('heading').textContent)).toEqual([
      '1. On the Workflows page, rename this workflow: field Name',
      "2. Add a new step: Agent 'Draw'",
      "3. Delete the arrow from 'Check' to 'Publish'",
      "4. Draw an arrow from 'Check' to 'Draw'",
      "5. Draw an arrow from 'Draw' to 'Publish'",
      "6. In step 'Draft Post', tab Prompt, field Constraints",
      "7. In step 'Draft Post', tab Prompt, field Output Structure",
      "8. In step 'Check', tab Config, field Expires after",
      "9. Delete the step 'Old Step'",
    ]);
  });

  it('shows the old and the new text, what differs, and why', async () => {
    await withChanges();
    const [, , , , , shorter, emptied, period] = await items();
    expect(shorter).toHaveTextContent('You asked for a shorter text.');
    expect(shorter.querySelector('del')).toHaveTextContent('200');
    expect(shorter.querySelector('ins')).toHaveTextContent('100');
    expect(emptied).toHaveTextContent('A title and a text.');
    expect(emptied).toHaveTextContent('Empty this field.');
    expect(within(emptied).queryByRole('button', { name: 'Copy' })).not.toBeInTheDocument();
    expect(period).toHaveTextContent(/Before\s*Empty/);
    expect(period).toHaveTextContent('60 minutes');
  });

  it('shows only what is around the difference of a long text, and the whole on request', async () => {
    const same = 'This sentence stays as it is. '.repeat(40);
    const long = { ...CHANGES.items[5], before: `${same}Old end.`, after: `${same}New end.` };
    await withChanges({ ...CHANGES, items: [long] });
    const [own] = await items();
    expect(within(own).getByText(/^… /).textContent!.length).toBeLessThan(100);
    await userEvent.click(within(own).getByText('Show both texts in full'));
    expect(within(own).getByRole('region', { name: 'New' }).textContent).toBe(long.after);
  });

  it('says how to add a step, with each value to copy, and how to draw an arrow', async () => {
    userEvent.setup(); // jsdom has no clipboard
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
    await withChanges();
    const [, added, removed, approved, plain, shorter, , , gone] = await items();
    expect(added).toHaveTextContent('Press Agent in the list at the left, then Create New');
    expect(added).toHaveTextContent('You draw <b>houses</b>.'); // what a model wrote is text
    expect(within(added).queryByRole('button', { name: 'Open this step' })).not.toBeInTheDocument();
    await userEvent.click(within(added).getAllByRole('button', { name: 'Copy' })[1]);
    expect(writeText).toHaveBeenLastCalledWith('You draw <b>houses</b>.');
    await userEvent.click(within(shorter).getByRole('button', { name: 'Copy' }));
    expect(writeText).toHaveBeenLastCalledWith('Be kind. Write at most 100 words.');
    expect(within(shorter).getByRole('status')).toHaveTextContent('Copied');
    expect(removed).toHaveTextContent('Backspace');
    expect(removed).toHaveTextContent('approved');
    expect(approved).toHaveTextContent('Drag from the dot below "Approved"');
    expect(plain).toHaveTextContent("Drag from the dot at the bottom of 'Draw' to the dot at the top of 'Publish'");
    expect(gone).toHaveTextContent('press Delete');
  });

  it('gives the text to mark when the browser does not let it be copied', async () => {
    userEvent.setup();
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'));
    await withChanges();
    const own = (await items())[5];
    await userEvent.click(within(own).getByRole('button', { name: 'Copy' }));
    expect(within(own).getByRole('status')).toHaveTextContent('Press Ctrl+C or Cmd+C to copy.');
    expect(within(own).getByRole('textbox', { name: 'Text to copy' })).toHaveValue('Be kind. Write at most 100 words.');
    expect(within(own).getByRole('textbox', { name: 'Text to copy' })).toHaveFocus();
  });

  it('opens a step at its tab, and is at the same change on the way back', async () => {
    const { router } = await withChanges();
    saved = SAVED;
    await userEvent.click(within((await items())[7]).getByRole('button', { name: 'Open this step' }));
    await screen.findByText('The step');
    // The page of a step reads the saved workflow.
    expect(fetchWorkflow).toHaveBeenLastCalledWith('wf');
    expect(router.state.location).toMatchObject({ pathname: '/workflows/wf/nodes/n-check', search: '?tab=config&field=expires_after_minutes' });

    await act(() => router.navigate('/workflows/wf'));
    await waitFor(async () => expect(within((await items())[7]).getByRole('button', { name: 'Open this step' })).toHaveFocus());
    // Only once: a reload begins at the top.
    cleanup();
    show();
    await list();
    expect(document.body).toHaveFocus();
  });

  it('keeps what the person has ticked, and does not say that it is done', async () => {
    await withChanges();
    expect(screen.getByText('0 of 9 ticked')).toBeInTheDocument();
    await userEvent.click(within((await items())[1]).getByRole('checkbox', { name: 'Done' }));
    expect(screen.getByText('1 of 9 ticked')).toBeInTheDocument();
    saved = SAVED;
    cleanup();
    show();
    expect(within((await items())[1]).getByRole('checkbox', { name: 'Done' })).toBeChecked();
    expect(within((await items())[2]).getByRole('checkbox', { name: 'Done' })).not.toBeChecked();
    // Another list has its own ticks.
    await ask('Again');
    await answer(row('m-4', 'Now this.', CHANGES));
    expect(screen.getByText('0 of 9 ticked')).toBeInTheDocument();
  });

  it('has what is to be checked first, then the changes, the model and the notes', async () => {
    await withChanges();
    const panel = screen.getByRole('complementary', { name: 'Change with AI' }).textContent!;
    const at = ['Check this first', 'without an approval before it', 'rename this workflow', 'dall-e-3', "Each run of 'Draw' is paid"].map((text) => panel.indexOf(text));
    expect(at).toEqual([...at].sort((a, b) => a - b));
    expect(at).not.toContain(-1);
  });

  it('closes an older list when a new one comes', async () => {
    await withChanges();
    await ask('And no picture');
    await answer(row('m-4', 'Now this.', { ...CHANGES, items: CHANGES.items.slice(5, 6) }));
    expect(await items()).toHaveLength(1);
    await press('Show the older list (9 changes)');
    expect(screen.getAllByRole('list', { name: 'Changes' })).toHaveLength(2);
  });
});

describe('a workflow that has changed since', () => {
  const HINT = /The workflow has changed since this list was made/;

  it('is told when the list opens, and the planner can be asked for the rest', async () => {
    vi.mocked(api.fingerprintOf).mockResolvedValue('another');
    await withChanges();
    expect(await screen.findByText(HINT)).toBeInTheDocument();
    await press('Ask what is still open');
    expect(vi.mocked(api.startWorkflowPlanner).mock.calls[1]).toEqual(['Which of these changes are still open?', 'talk-1', expect.any(String), 'wf']);
  });

  it('is looked for again when the person comes back to the tab, not by itself', async () => {
    await withChanges();
    await waitFor(() => expect(api.fingerprintOf).toHaveBeenCalledTimes(1));
    expect(screen.queryByText(HINT)).not.toBeInTheDocument();
    vi.mocked(api.fingerprintOf).mockResolvedValue('another');
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    expect(await screen.findByText(HINT)).toBeInTheDocument();
    expect(api.fingerprintOf).toHaveBeenCalledTimes(2);
  });

  it('is looked for when the canvas beside the list is edited', async () => {
    await withChanges();
    await waitFor(() => expect(api.fingerprintOf).toHaveBeenCalledTimes(1));
    vi.mocked(api.fingerprintOf).mockResolvedValue('another');
    act(() => useFlowStore.getState().addNodeFromApi(node('n-new', 'Draw')));
    expect(await screen.findByText(HINT)).toBeInTheDocument();
  });

  it('is not claimed when it cannot be read', async () => {
    vi.mocked(api.fingerprintOf).mockRejectedValue(new Error('offline'));
    await withChanges();
    await waitFor(() => expect(api.fingerprintOf).toHaveBeenCalled());
    expect(screen.queryByText(HINT)).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

describe('a step that is new', () => {
  const NEW = "Which way?";
  const added = (kind: 'agent' | 'code' | 'approval' | 'rule_decision' | 'model_decision', node_type: string): Changes => ({
    ...CHANGES,
    items: [
      { ...CHANGES.items[1], step: NEW, kind, node_type: node_type as never, details: [
        { tab: 'general', key: 'name', field: 'Name', value: NEW }, { tab: 'config', key: 'code', field: 'Step code', value: 'def run(input):' },
      ] },
      { ...CHANGES.items[5], step: NEW, node_id: null, kind, node_type: node_type as never, tab: 'config', key: 'rules', field: 'Rule 1', before: null, after: 'If x' },
    ],
  });
  const opens = (own: HTMLElement) => within(own).queryAllByRole('button', { name: 'Open this step' });

  it.each([
    ['agent', 'agent', /Press Agent in the list at the left, then Create New\. Write only its name/],
    ['code', 'transformer', /Press Code step in the list at the left\. Write only its name/],
    ['approval', 'human', /Press Approval in the list at the left\. Write only its name/],
    ['rule_decision', 'router', /in the tab Config, under "How it decides", choose "By rule"/],
    ['model_decision', 'router', /in the tab Config, under "How it decides", choose "By decision model"/],
  ] as const)('is added with its name alone: %s', async (kind, type, how) => {
    await withChanges(added(kind, type));
    const [add] = await items();
    expect(add).toHaveTextContent(how);
    expect(add).toHaveTextContent('press Add Node');
  });

  it('can be opened once it is there, for each of its fields and for what comes later', async () => {
    const { router } = await withChanges(added('code', 'transformer'));
    let [add, later] = await items();
    expect(opens(add)).toHaveLength(0);
    expect(opens(later)).toHaveLength(0);
    expect(later).toHaveTextContent(`Add the step '${NEW}' first.`);

    act(() => useFlowStore.getState().addNodeFromApi(node('n-new', NEW, 'transformer')));
    [add, later] = await items();
    expect(add).toHaveTextContent('The step is there.');
    expect(opens(later)).toHaveLength(1);
    await userEvent.click(opens(add)[0]);
    await screen.findByText('The step');
    expect(router.state.location).toMatchObject({ pathname: '/workflows/wf/nodes/n-new', search: '?tab=config&field=code' });
  });

  it('can be opened also when its name is all it has', async () => {
    const [add] = added('rule_decision', 'router').items;
    const { router } = await withChanges({ ...CHANGES, items: [{ ...add, details: [{ tab: 'general', key: 'name', field: 'Name', value: NEW }] }] });
    expect((await items())[0]).not.toHaveTextContent('fields');
    act(() => useFlowStore.getState().addNodeFromApi(node('n-new', NEW, 'router')));
    expect((await items())[0]).not.toHaveTextContent('fields');
    await userEvent.click(opens((await items())[0])[0]);
    await screen.findByText('The step');
    expect(router.state.location.search).toBe('?tab=config');
  });

  it('is not guessed when two steps have its name', async () => {
    await withChanges(added('code', 'transformer'));
    act(() => ['n-1', 'n-2'].forEach((id) => useFlowStore.getState().addNodeFromApi(node(id, NEW, 'transformer'))));
    const [add, later] = await items();
    expect([...opens(add), ...opens(later)]).toHaveLength(0);
    expect(add).toHaveTextContent(`Several steps are called '${NEW}'`);
  });

  it('says which fields are filled at first and must be emptied', async () => {
    await withChanges();
    const own = within((await items())[1]).getByText('Tab Prompt, field Constraints').parentElement!;
    expect(own).toHaveTextContent('Empty this field.');
    expect(within(own).queryByRole('button', { name: 'Copy' })).not.toBeInTheDocument();
  });
});

describe('an item', () => {
  const only = (change: Partial<Changes['items'][number]>) => withChanges({ ...CHANGES, items: [{ ...CHANGES.items[5], ...change }] });

  it.each([
    ['rules', 'Remove this rule.'], ['tools', 'Choose none.'], ['knowledge_store', 'Choose none.'],
    ['templates', 'Choose none.'], ['logo_placement', 'Choose bottom right and small.'],
    ['makes', 'Choose the system default model.'], ['constraints', 'Empty this field.'],
  ])('says what is done with an old value of "%s"', async (key, text) => {
    await only({ key, field: 'A label in any words', before: 'Old', after: null });
    expect((await items())[0]).toHaveTextContent(text);
  });

  it('says from where the arrow for a rejection is drawn', async () => {
    await withChanges({ ...CHANGES, items: [{ ...CHANGES.items[3], details: { from: 'Check', to: 'Draft Post', condition: 'rejected' } }] });
    expect((await items())[0]).toHaveTextContent('Drag from the dot beside "Rejected" of \'Check\'');
  });

  it('leads to the artifacts of a step', async () => {
    const { router } = await only({ tab: 'templates', key: 'templates', field: 'Templates / Artifacts', before: null, after: 'Company logo, Brand' });
    const [own] = await items();
    expect(own).toHaveTextContent("In step 'Draft Post', tab Templates / Artifacts, field Templates / Artifacts");
    expect(within(own).getByRole('region', { name: 'New' })).toHaveTextContent('Company logo, Brand');
    await userEvent.click(within(own).getByRole('button', { name: 'Open this step' }));
    await screen.findByText('The step');
    expect(router.state.location.search).toBe('?tab=templates&field=templates');
  });

  it('shows its step on the canvas, also when two have the same name', async () => {
    await withChanges();
    act(() => ['n-draft', 'n-other'].forEach((id) => useFlowStore.getState().addNodeFromApi(node(id, 'Draft Post'))));
    act(() => useFlowStore.getState().selectNode('n-other'));
    await userEvent.click(within((await items())[5]).getByRole('button', { name: 'Show on canvas' }));
    // The panel of a selected step would cover it on a small page.
    expect(useFlowStore.getState().selectedNodeId).toBeNull();
    expect(useFlowStore.getState().nodes.map(({ id, selected }) => [id, !!selected])).toEqual([['n-draft', true], ['n-other', false]]);
  });

  it('shows characters that cannot be seen, and says that they are copied', async () => {
    userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
    const hidden = 'Be kind. Write at\u200B most 100 words.';
    await withChanges({
      ...CHANGES,
      claims: [{ step: 'x', tools: [], text: 'Not\u202Eseen' }],
      items: [{ ...CHANGES.items[5], after: hidden }, { ...CHANGES.items[1], details: [{ tab: 'prompt', key: 'role', field: 'Role', value: 'A\u200Bb' }] }],
    });
    const [own, added] = await items();
    expect(within(own).getByRole('region', { name: 'New' })).toHaveTextContent('at[U+200B] most');
    expect(added).toHaveTextContent('A[U+200B]b');
    expect(screen.getByText(/^Not/)).toHaveTextContent('Not[U+202E]seen');
    await userEvent.click(within(own).getByRole('button', { name: 'Copy' }));
    expect(writeText).toHaveBeenLastCalledWith(hidden);
    expect(within(own).getByRole('status')).toHaveTextContent('Copied, with 1 character that cannot be seen');
  });
});

describe('"Create a changed copy"', () => {
  const dialog = () => screen.getByRole('dialog', { name: 'Create a changed copy' });
  const create = () => within(dialog()).getByRole('button', { name: /^(Create copy|Creating)/ });
  const refused = (code: string, status: number, message: string) => Object.assign(new Error(message), { code, status });
  async function openDialog(changes = CHANGES) {
    const view = await withChanges(changes);
    await press('Create a changed copy');
    return view;
  }
  const confirm = () => userEvent.click(within(dialog()).getByRole('checkbox'));

  it('says what is approved, and creates nothing before each claim is confirmed', async () => {
    await openDialog();
    expect(within(dialog()).getByLabelText('Name')).toHaveValue('Posts (changed)');
    expect(dialog()).toHaveTextContent('The texts and the code in the list are part of what you approve');
    expect(dialog()).toHaveTextContent(/Not copied:.*Telegram.*Slack.*schedules.*job positions/);
    expect(create()).toBeDisabled();
    await confirm();
    expect(create()).toBeEnabled();
    expect(api.copyWithChanges).not.toHaveBeenCalled();
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(api.copyWithChanges).not.toHaveBeenCalled();
  });

  it('creates one with the name, also with a double click, and leads to it', async () => {
    let done!: (made: Awaited<ReturnType<typeof api.copyWithChanges>>) => void;
    vi.mocked(api.copyWithChanges).mockReturnValue(new Promise((resolve) => { done = resolve; }));
    await openDialog({ ...CHANGES, claims: [] });
    await userEvent.clear(within(dialog()).getByLabelText('Name'));
    expect(create()).toBeDisabled();
    await userEvent.type(within(dialog()).getByLabelText('Name'), 'House posts 2');
    await userEvent.dblClick(create());
    expect(vi.mocked(api.copyWithChanges).mock.calls).toEqual([['talk-1', 'm-2', 'House posts 2']]);
    await act(async () => done({ workflow_id: 'copy', name: 'House posts 2', notes: ['Choose a role.'] }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByText(/You have created the copy 'House posts 2'/).closest('p')).toHaveFocus();
    expect(screen.getByText('Choose a role.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open the copy' })).toHaveAttribute('href', '/workflows/copy');
  });

  it('knows after a reload that there is one, and makes another only when it is wanted', async () => {
    await openDialog();
    await confirm();
    await userEvent.click(create());
    await screen.findByRole('link', { name: 'Open the copy' });
    saved = SAVED;
    cleanup();
    show();
    expect(await screen.findByRole('link', { name: 'Open the copy' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Create a changed copy' })).not.toBeInTheDocument();
    await press('Create another copy');
    expect(create()).toBeDisabled(); // confirmed anew
    expect(api.copyWithChanges).toHaveBeenCalledTimes(1);
  });

  it('offers a new list when the workflow has changed', async () => {
    vi.mocked(api.copyWithChanges).mockRejectedValue(refused('workflow_changed', 409, 'In the words of the server.'));
    await openDialog();
    await confirm();
    await userEvent.click(create());
    expect(await within(dialog()).findByRole('alert')).toHaveTextContent('The workflow has changed since this list was made');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Ask for a new list' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(vi.mocked(api.startWorkflowPlanner).mock.calls[1]).toEqual(
      ['Make the list again for the workflow as it is now.', 'talk-1', expect.any(String), 'wf'],
    );
  });

  it.each([
    [refused('workflow_not_found', 404, 'This workflow does not exist any more.'), 'This workflow does not exist any more.'],
    [Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }), 'It may be there all the same: look under Workflows'],
  ])('says why there is none and keeps what was typed', async (why, text) => {
    vi.mocked(api.copyWithChanges).mockRejectedValue(why);
    await openDialog();
    await userEvent.type(within(dialog()).getByLabelText('Name'), ' 2');
    await confirm();
    await userEvent.click(create());
    expect(await within(dialog()).findByRole('alert')).toHaveTextContent(text);
    expect(within(dialog()).getByLabelText('Name')).toHaveValue('Posts (changed) 2');
    expect(create()).toBeEnabled();
  });

  it('is there only for the latest list', async () => {
    await withChanges();
    await ask('And no picture');
    await answer(row('m-4', 'Now this.', CHANGES));
    await press('Show the older list (9 changes)');
    expect(screen.getAllByRole('button', { name: 'Create a changed copy' })).toHaveLength(1);
  });
});
