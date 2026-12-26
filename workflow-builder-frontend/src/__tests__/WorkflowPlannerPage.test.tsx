import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';
import WorkflowPlannerPage from '../pages/WorkflowPlannerPage';
import * as api from '../api/workflowPlanner';
import * as exchange from '../api/exchange';
import { followRun, terminateRun } from '../api/runs';
import { useUIStore } from '../stores/uiStore';
import { useFlowStore } from '../stores/flowStore';
import type { Proposal, WorkflowPlannerEvent, WorkflowPlannerRow } from '../types/workflowPlanner';
import { asRole } from './asRole';
import { proposalOf } from './workflowProposal';

vi.mock('../api/workflowPlanner');
vi.mock('../api/runs', () => ({ followRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn() }));
vi.mock('../api/exchange', () => ({ importBundle: vi.fn(), downloadBundleAsFile: vi.fn() }));

const CLAIMS = [{ step: 'Look up order', tools: ['Shop'] }, { step: 'Add up', tools: ['Mail', 'Drive'] }];
const MADE = {
  workflows: [{ original_id: 'workflow', new_id: 'new-workflow', name: 'Expense check' }], agents: [],
  warnings: [{ entity_type: 'node', entity_name: 'Look up order', field: 'skills', message: 'Shop is missing here.' }],
};

/** What the server says about the run that is followed. */
let says: (event: WorkflowPlannerEvent) => void;
let saved: WorkflowPlannerRow[];

const row = (content: string, metadata?: WorkflowPlannerRow['metadata']): WorkflowPlannerRow => ({
  id: content, role: 'assistant', content, message_type: metadata?.proposal ? 'proposal' : 'message', metadata: metadata ?? {},
});
const proposed = (proposal: Proposal, content = `Here is ${proposal.plan.name}.`) => row(content, { proposal });
/** What stands in the details of a step, by its label. */
const detail = (step: HTMLElement, label: string) => within(step).getByText(label, { selector: 'dt' }).nextElementSibling;

function show(conversationId: string | null = null) {
  const router = createMemoryRouter(
    [{ path: '/workflows/planner', element: <WorkflowPlannerPage /> }, { path: '/workflows/:id', element: <p>The editor</p> }],
    { initialEntries: [{ pathname: '/workflows/planner', state: { conversationId } }] },
  );
  return { router, ...render(<RouterProvider router={router} />) };
}

const button = (name: string | RegExp) => screen.getByRole('button', { name });
const press = (name: string | RegExp) => userEvent.click(button(name));
const box = () => screen.getByRole('textbox');
const answer = (message: WorkflowPlannerRow) => act(async () => says({ type: 'done', message }));
async function ask(text: string) {
  await userEvent.type(box(), `${text}{Enter}`);
  await waitFor(() => expect(button('Stop')).toBeInTheDocument());
}
/** jsdom has no `file.text()`. */
const textOf = (file: File) => new Promise<string>((resolve) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result as string);
  reader.readAsText(file);
});
/** A page on which this has just been proposed. */
async function withProposal(proposal = proposalOf('Expense check')) {
  const view = show();
  await ask('Check expenses');
  await answer(proposed(proposal));
  return view;
}

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  useUIStore.setState({ toasts: [] });
  // As in newer browsers. jsdom has none.
  Element.prototype.scrollIntoView = vi.fn(() => Promise.resolve()) as never;
  asRole('Builder');
  saved = [];
  vi.mocked(api.listWorkflowPlannerConversations).mockResolvedValue({ conversations: [{ id: 'talk-1', title: 'Expenses' }] });
  vi.mocked(api.getWorkflowPlannerConversation).mockImplementation(async (id) => ({ id, title: '', messages: saved }));
  vi.mocked(api.startWorkflowPlanner).mockResolvedValue({ run_id: 'run-1', conversation_id: 'talk-1' });
  vi.mocked(followRun).mockImplementation((_id, onEvent) => {
    says = onEvent as unknown as typeof says;
    return new AbortController();
  });
  vi.mocked(exchange.importBundle).mockResolvedValue(MADE);
});

it('names the agent that a step shares, and what only this step is told', async () => {
  const proposal = proposalOf('Expense check');
  proposal.plan.steps[0].agent = 'Order Desk';
  const nodes = proposal.bundle.workflows[0].nodes as { name: string; config: object }[];
  nodes.find(({ name }) => name === 'Look up order')!.config = { agent_link: { agent_id: 'a-1', version: null }, step_instructions: 'Only of May.' };
  await withProposal(proposal);
  const [step] = within(screen.getByRole('list', { name: 'Steps' })).getAllByRole('listitem');
  expect(step).toHaveTextContent('Uses the shared agent Order Desk');
  expect(detail(step, 'Shared agent')!.querySelector('a')).toHaveAttribute('href', '/agents/a-1');
  expect(detail(step, 'Instructions only for this step')).toHaveTextContent('Only of May.');
  expect(within(step).queryByText('Role')).not.toBeInTheDocument();
});

describe('the conversation', () => {
  it('begins with examples that fill the box and send nothing', async () => {
    show();
    await press(/^Read each invoice/);
    expect((box() as HTMLTextAreaElement).value).toMatch(/^Read each invoice/);
    expect(box()).toHaveFocus();
    expect(api.startWorkflowPlanner).not.toHaveBeenCalled();
  });

  it('sends the wish once, shows what the planner does, and a question as its answer', async () => {
    show();
    await ask('Check expenses');
    expect(vi.mocked(api.startWorkflowPlanner).mock.calls).toEqual([['Check expenses', null, expect.any(String)]]);
    act(() => says({ type: 'phase_update', phase: 'workflow', content: 'Checking the workflow' }));
    expect(screen.getByText('Checking the workflow')).toBeInTheDocument();
    await answer(row('Which limits do you have?'));
    expect(screen.getByText('Which limits do you have?')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(box()).toHaveFocus();
    expect(api.getWorkflowPlannerConversation).not.toHaveBeenCalled();
  });

  it('is in the list as soon as it has begun', async () => {
    vi.mocked(api.listWorkflowPlannerConversations).mockResolvedValueOnce({ conversations: [] });
    show();
    expect(await screen.findByText('No conversations yet')).toBeInTheDocument();
    await ask('Check expenses');
    expect(await screen.findByRole('button', { name: 'Expenses' })).toHaveAttribute('aria-current', 'true');
  });

  it('can be stopped', async () => {
    vi.mocked(terminateRun).mockResolvedValue({ terminated: true, outcome: 'not_yet', message: '' } as never);
    show();
    await ask('Check expenses');
    await press('Stop');
    expect(terminateRun).toHaveBeenCalledWith('run-1');
    act(() => says({ type: 'terminated', message: row('Planning was stopped.', { type: 'stopped' }) }));
    expect(screen.getByText('Planning was stopped.')).toHaveAttribute('role', 'status');
  });

  it('is there again after the page is loaded again, and its approval is asked once more', async () => {
    const { router, unmount } = await withProposal();
    await press('Approve');
    expect(button('Create workflow')).toBeInTheDocument();
    unmount();
    saved = [{ ...row('Check expenses'), role: 'user' }, proposed(proposalOf('Expense check'))];
    show((router.state.location.state as { conversationId: string }).conversationId);
    expect(await screen.findByRole('heading', { name: 'Expense check' })).toBeInTheDocument();
    expect(api.getWorkflowPlannerConversation).toHaveBeenCalledWith('talk-1');
    expect(screen.queryByRole('button', { name: 'Create workflow' })).not.toBeInTheDocument();
    expect(button('Approve')).toBeEnabled();
  });

  it('says so when it was deleted while the planner worked', async () => {
    show();
    await ask('Check expenses');
    vi.mocked(api.getWorkflowPlannerConversation).mockRejectedValue(new Error('This conversation does not exist.'));
    await act(async () => says({ type: 'done', message: null }));
    expect(await screen.findByRole('alert')).toHaveTextContent('This conversation does not exist.');
  });

  it('says why no workflow came of it, each reason once, and how to go on', async () => {
    show();
    await ask('Do everything');
    await answer(row('This is still wrong:\n- No way leads to End.', { problems: ['No way leads to End.', 'The tool is missing.'] }));
    expect(screen.getAllByText('No way leads to End.')).toHaveLength(1);
    expect(screen.getByText('The tool is missing.')).toBeInTheDocument();
    expect(screen.getByText(/Describe it differently/)).toBeInTheDocument();
  });
});

describe('a proposal', () => {
  const steps = () => within(screen.getByRole('list', { name: 'Steps' })).getAllByRole('listitem');

  it('lists its steps in order with name, kind, reason and what comes next', async () => {
    await withProposal();
    expect(steps().map((step) => within(step).getAllByRole('button')[0].textContent)).toEqual([
      '1.Look up orderAgent', '2.Add upCode step', '3.Large amount?Decision', '4.Manager approvesApproval', '5.Look again?Decision',
    ]);
    const [agent, , rules, approval, decision] = steps();
    expect(agent).toHaveTextContent('Everything else needs the order.');
    expect(agent).not.toHaveTextContent('Looks the order up');
    expect(rules).toHaveTextContent(
      'Next: total > 1000 or customer.kind contains new since the last quarter: Manager approves; Otherwise: End',
    );
    expect(approval).toHaveTextContent('Next: Approved: End; Rejected: Look again?');
    expect(decision).toHaveTextContent('Next: Look up order; End');
    expect(screen.getByText(/Choose a role in 'Manager approves'/)).toBeInTheDocument();
  });

  it('shows all that is approved with each step', async () => {
    await withProposal();
    const [agent, code, rules, approval, decision] = steps();
    expect(detail(agent, 'Role')).toHaveTextContent('A careful clerk');
    // What a model wrote is text.
    expect(detail(agent, 'Task')).toHaveTextContent('Find the order <b>by its number</b>.');
    expect(detail(agent, 'Limits')).toHaveTextContent('Change nothing.');
    expect(detail(agent, 'Structure of the answer')).toHaveTextContent('total: a number');
    expect(detail(agent, 'Form of the answer')).toHaveTextContent('JSON');
    expect(detail(agent, 'Tools')).toHaveTextContent('Shop, My Word');
    expect(detail(agent, 'Documents')).toHaveTextContent('Needs a knowledge store');
    expect(detail(code, 'What it does')).toHaveTextContent('Adds the lines');
    expect(detail(code, 'Code')).toHaveTextContent('def run(input):');
    expect(detail(code, 'Sample input')).toHaveTextContent('{"lines": [7]}');
    expect([...detail(rules, 'The first rule that fits decides')!.children].map((line) => line.textContent)).toEqual([
      'total > 1000: Manager approves', 'customer.kind contains new since the last quarter: Manager approves', 'Otherwise: End',
    ]);
    expect(detail(approval, 'Question for the reviewer')).toHaveTextContent('May this be paid?');
    expect(detail(approval, 'Time to answer')).toHaveTextContent('2 days. After that it counts as rejected.');
    expect(detail(decision, 'Question for the model')).toHaveTextContent('Does the comment say what to change?');
    expect(detail(decision, 'It chooses one of')).toHaveTextContent('Look up order, End');
    expect(detail(decision, 'When it is not sure')).toHaveTextContent('End');
    expect(screen.getByText(/You also approve the instructions of the steps/)).toBeInTheDocument();
  });

  it('shows the model for images with its options and price, without opening anything', async () => {
    await withProposal();
    const [agent, code] = steps();
    expect(agent).toHaveTextContent('Makes an image with dall-e-3');
    expect(agent).toHaveTextContent('Quality: hd, Sound: Off');
    expect(within(agent).getByText('Price not known').closest('details')).toBeNull();
    expect(code).not.toHaveTextContent('Price not known');
  });

  it('says with which tools a step asks before each action', async () => {
    await withProposal();
    expect(screen.getAllByText(/^Templates \/ Artifacts:/).map((line) => line.textContent)).toEqual(['Templates / Artifacts: Price list, Brand']);
    expect(screen.getAllByText(/^Asks for an approval/).map((line) => line.textContent)).toEqual([
      'Asks for an approval before each action with Shop.',
    ]);
  });

  it('marks the chosen step in the diagram, and one that is pressed there in the list', async () => {
    useFlowStore.setState({ nodes: [], edges: [] });
    await withProposal();
    const drawn = (id: string) => screen.getByTestId(`rf__node-${id}`);
    await press(/Add up/);
    expect(drawn('step-2').querySelector('.ring-focus')).toBeInTheDocument();
    expect(drawn('step-1').querySelector('.ring-focus')).not.toBeInTheDocument();
    act(() => drawn('step-3').click());
    expect(button(/Large amount\?/)).toHaveAttribute('aria-pressed', 'true');
    expect(button(/Add up/)).toHaveAttribute('aria-pressed', 'false');
    expect(useFlowStore.getState().nodes).toEqual([]);
  });

  it('stays in sight while the planner works on a change, and "Ask for a change" goes to the box', async () => {
    await withProposal();
    await press('Ask for a change');
    expect(box()).toHaveFocus();
    await ask('Without the approval');
    expect(screen.getByRole('heading', { name: 'Expense check' })).toBeInTheDocument();
    expect(button('Ask for a change')).toBeDisabled();
  });

  it('can be opened again when it is older, is called so, and cannot be approved then', async () => {
    await withProposal();
    await ask('Shorter');
    await answer(proposed(proposalOf('Short check')));
    expect(screen.getByRole('heading', { name: 'Short check' })).toBeInTheDocument();
    await press(/^Proposal 1: Expense check, 5 steps/);
    expect(screen.getByRole('heading', { name: 'Expense check' })).toBeInTheDocument();
    expect(screen.getByText(/This is an older proposal/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    await press('Show the latest');
    expect(screen.getByRole('heading', { name: 'Short check' })).toBeInTheDocument();
    expect(button('Approve')).toBeEnabled();
  });
});

describe('the approval', () => {
  it('is of the new proposal, also when an older one was open', async () => {
    await withProposal();
    await ask('Shorter');
    await answer(proposed(proposalOf('Short check')));
    await press(/^Proposal 1:/);
    await ask('Longer');
    expect(screen.getByRole('heading', { name: 'Expense check' })).toBeInTheDocument();
    await answer(proposed(proposalOf('Long check')));
    expect(screen.getByRole('heading', { name: 'Long check' })).toBeInTheDocument();
    expect(screen.queryByText(/This is an older proposal/)).not.toBeInTheDocument();
    expect(button('Approve')).toBeEnabled();
  });

  it('needs each claim to be confirmed, and is taken back with one of them', async () => {
    await withProposal(proposalOf('Expense check', CLAIMS));
    expect(button('Approve')).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox', { name: "I confirm that 'Look up order' only reads with Shop." }));
    expect(button('Approve')).toBeDisabled();
    const other = screen.getByRole('checkbox', { name: "I confirm that 'Add up' only reads with Mail and Drive." });
    await userEvent.click(other);
    expect(screen.queryByRole('button', { name: 'Create workflow' })).not.toBeInTheDocument();
    await press('Approve');
    expect(button('Create workflow')).toBeInTheDocument();
    expect(button('Download JSON')).toBeInTheDocument();
    await userEvent.click(other);
    expect(screen.queryByRole('button', { name: 'Create workflow' })).not.toBeInTheDocument();
    expect(button('Approve')).toBeDisabled();
  });

  it('shows a claim that has its own words as it is', async () => {
    const text = "'Draw House' makes an image, which is paid, without an approval before it.";
    await withProposal(proposalOf('House post', [{ step: 'Draw House', tools: [], text }]));
    expect(screen.getByRole('checkbox', { name: text })).not.toBeChecked();
    expect(button('Approve')).toBeDisabled();
  });

  it('does not go over to a new proposal, but stays while an older one is looked at', async () => {
    await withProposal();
    await ask('Shorter');
    await answer(proposed(proposalOf('Short check')));
    await press('Approve');
    await press(/^Proposal 1:/);
    await press('Show the latest');
    expect(button('Create workflow')).toBeInTheDocument();
    await ask('Longer');
    await answer(proposed(proposalOf('Long check')));
    expect(screen.queryByRole('button', { name: 'Create workflow' })).not.toBeInTheDocument();
    expect(button('Approve')).toBeEnabled();
  });

  it('gives the focus to what it says, and a double click on Approve creates nothing', async () => {
    await withProposal();
    await press('Approve');
    expect(screen.getByText(/^Approved\./)).toHaveFocus();
    fireEvent.click(button('Create workflow'), { detail: 2 });
    expect(exchange.importBundle).not.toHaveBeenCalled();
  });
});

describe('after the approval', () => {
  const placesOf = (bundle: exchange.ExportBundleResponse) =>
    bundle.workflows[0].nodes.map((node) => (node.config as { position?: { x: number; y: number } }).position);

  it('downloads the bundle with the places of the diagram, and leaves the proposal as it was', async () => {
    const proposal = proposalOf('Expense check / 2');
    await withProposal(proposal);
    await press('Approve');
    await press('Download JSON');
    const [bundle, name] = vi.mocked(exchange.downloadBundleAsFile).mock.calls[0];
    expect(name).toBe('Expense-check-2.json');
    const places = placesOf(bundle);
    expect(places.every((place) => Number.isFinite(place?.x) && Number.isFinite(place?.y))).toBe(true);
    expect(new Set(places.map((place) => JSON.stringify(place))).size).toBe(places.length);
    expect(bundle.workflows[0].nodes[2].config).toMatchObject({ output_format: 'json' });
    expect(placesOf(proposal.bundle).every((place) => place === undefined)).toBe(true);
    expect(exchange.importBundle).not.toHaveBeenCalled();
  });

  it('creates it once, shows what the import warns of, and opens it in the editor', async () => {
    let made!: (answer: typeof MADE) => void;
    vi.mocked(exchange.importBundle).mockReturnValue(new Promise((resolve) => { made = resolve; }));
    await withProposal();
    await press('Approve');
    await press('Create workflow');
    await userEvent.click(button('Creating…'));
    expect(exchange.importBundle).toHaveBeenCalledTimes(1);
    const sent = JSON.parse(await textOf(vi.mocked(exchange.importBundle).mock.calls[0][0]));
    expect(placesOf(sent)).not.toContain(undefined);

    await act(async () => made(MADE));
    const report = within(screen.getByRole('dialog'));
    expect(report.getByText('Shop is missing here.')).toBeInTheDocument();
    await userEvent.click(report.getByRole('button', { name: 'Done' }));
    // It is there: a second one is not offered.
    expect(screen.queryByRole('button', { name: 'Create workflow' })).not.toBeInTheDocument();
    expect(screen.getByText('You have created a workflow from this proposal.')).toHaveFocus();
    await userEvent.click(screen.getByRole('link', { name: 'Open in the editor' }));
    expect(screen.getByText('The editor')).toBeInTheDocument();
  });

  it('keeps everything when the server refuses, with its sentence, and can try again', async () => {
    vi.mocked(exchange.importBundle).mockRejectedValueOnce(Object.assign(new Error('The step has no tool.'), { status: 400 }));
    await withProposal();
    await press('Approve');
    await press('Create workflow');
    expect(await screen.findByRole('alert')).toHaveTextContent('"Expense check" was not created. The step has no tool.');
    expect(screen.getByRole('alert')).not.toHaveTextContent(/may be there/);
    await press('Create workflow');
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(screen.queryByText(/was not created/)).not.toBeInTheDocument();
  });

  it.each([
    ['another conversation is opened', () => userEvent.click(screen.getByRole('button', { name: 'Expenses' }))],
    ['a new chat is begun', () => press('New Chat')],
    ['the next message is sent', () => ask('Without the tool')],
  ])('does not show why it was refused any more when %s', async (_what, act_) => {
    vi.mocked(exchange.importBundle).mockRejectedValue(Object.assign(new Error('The step has no tool.'), { status: 400 }));
    vi.mocked(api.startWorkflowPlanner).mockResolvedValue({ run_id: 'run-1', conversation_id: 'talk-2' });
    await withProposal();
    await press('Approve');
    await press('Create workflow');
    expect(await screen.findByRole('alert')).toHaveTextContent('The step has no tool.');
    await act_();
    expect(screen.queryByText(/The step has no tool/)).not.toBeInTheDocument();
  });

  it('says it in a notice when another conversation is open by then', async () => {
    let refuse!: (why: Error) => void;
    vi.mocked(exchange.importBundle).mockReturnValue(new Promise((_resolve, reject) => { refuse = reject; }));
    await withProposal();
    await press('Approve');
    await press('Create workflow');
    await press('New Chat');
    await act(async () => refuse(Object.assign(new Error('The step has no tool.'), { status: 400 })));
    expect(screen.queryByText(/The step has no tool/)).not.toBeInTheDocument();
    expect(useUIStore.getState().toasts.map(({ message }) => message)).toEqual(['"Expense check" was not created. The step has no tool.']);
  });

  it('knows after a reload what was created, and makes a second one only when it is wanted', async () => {
    const { unmount } = await withProposal();
    await press('Approve');
    await press('Create workflow');
    await screen.findByRole('dialog');
    unmount();
    saved = [{ ...row('Check expenses'), role: 'user' }, proposed(proposalOf('Expense check'))];
    show('talk-1');
    expect(await screen.findByText('You have created a workflow from this proposal.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open in the editor' })).toHaveAttribute('href', '/workflows/new-workflow');
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(screen.getByText(/press Change with AI/)).toBeInTheDocument();

    await press('Create it again');
    expect(screen.getByText(/This makes a second workflow\./)).toHaveFocus();
    expect(exchange.importBundle).toHaveBeenCalledTimes(1);
    await press('Approve');
    await press('Create workflow');
    await screen.findByRole('dialog');
    expect(exchange.importBundle).toHaveBeenCalledTimes(2);

    // Another proposal has none yet.
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Done' }));
    await ask('Shorter');
    await answer(proposed(proposalOf('Short check')));
    expect(button('Approve')).toBeEnabled();
    expect(screen.queryByRole('link', { name: 'Open in the editor' })).not.toBeInTheDocument();
  });

  it('says that it may be there when no answer came', async () => {
    vi.mocked(exchange.importBundle).mockRejectedValue(Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }));
    await withProposal();
    await press('Approve');
    await press('Create workflow');
    expect(await screen.findByRole('alert')).toHaveTextContent(/look under Workflows before you try again/);
  });
});

it('a Viewer cannot plan', () => {
  asRole('Viewer');
  show();
  expect(screen.getByText(/Builder role/)).toBeInTheDocument();
  expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
});
