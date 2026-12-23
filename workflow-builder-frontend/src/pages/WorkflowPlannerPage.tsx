import { useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { ArrowLeft, Workflow } from 'lucide-react';
import { downloadBundleAsFile, importBundle, type ImportBundleResponse } from '../api/exchange';
import {
  deleteWorkflowPlannerConversation, getWorkflowPlannerConversation, listWorkflowPlannerConversations, startWorkflowPlanner,
} from '../api/workflowPlanner';
import ImportReportModal from '../components/exchange/ImportReportModal';
import TopBar from '../components/layout/TopBar';
import PlannerChat from '../components/planner/PlannerChat';
import PlannerSidebar from '../components/planner/PlannerSidebar';
import ProposalPanel, { APPROVAL_STATE, type Review } from '../components/planner/ProposalPanel';
import Button from '../components/shared/Button';
import NeedsBuilderRole from '../components/shared/NeedsBuilderRole';
import SaveError from '../components/shared/SaveError';
import { useFocusAfterQuestion } from '../hooks/useFocusAfterQuestion';
import { useOnce } from '../hooks/useOnce';
import { usePlanner } from '../hooks/usePlanner';
import { useCanBuild } from '../hooks/useRole';
import type {
  Proposal, WorkflowPlannerEvent, WorkflowPlannerLine, WorkflowPlannerRow, WorkflowPlannerTalk,
} from '../types/workflowPlanner';
import { useUIStore } from '../stores/uiStore';
import { createdFrom, noteCreated } from '../utils/createdWorkflows';
import { mayHaveBegun } from '../utils/failedRequest';
import { bundleWithPlaces, fileNameOf, stepsOf } from '../utils/proposal';

const EXAMPLES = [
  'Read each invoice I send, check the total, and ask me before anything above 1,000 euros is approved.',
  'Answer questions from customers with our documents. When the answer is not there, ask a person.',
  'Check an expense against our limits, let a manager approve it, and then write a short summary.',
];

const NOT_CONFIRMED: Review = { confirmed: new Set(), approved: false };

const lineOf = ({ id, role, content, metadata }: WorkflowPlannerRow): WorkflowPlannerLine => ({
  id,
  role,
  content,
  proposal: metadata?.proposal,
  // The planner often lists them in its answer already.
  problems: metadata?.problems?.filter((problem) => !content.includes(problem)),
});

/** The last event brings the message that was saved. */
const resultIn = ({ type, message }: WorkflowPlannerEvent) =>
  (type === 'done' && message && typeof message === 'object' ? lineOf(message) : undefined);

const countOf = (proposal: Proposal) => {
  const count = stepsOf(proposal).length;
  return `${count} ${count === 1 ? 'step' : 'steps'}`;
};

export default function WorkflowPlannerPage() {
  const navigate = useNavigate();
  const canBuild = useCanBuild();
  return (
    <>
      <TopBar title="Plan a workflow">
        <Button variant="ghost" size="sm" onClick={() => navigate('/workflows')}>
          <ArrowLeft size={14} aria-hidden /> Back to Workflows
        </Button>
      </TopBar>
      {canBuild ? <Planner /> : <div className="p-4 md:p-6"><NeedsBuilderRole /></div>}
    </>
  );
}

function Planner() {
  const navigate = useNavigate();
  const location = useLocation();
  // In the history of the browser, so that it is open again when the page is loaded again.
  const conversationId = (location.state as { conversationId?: string } | null)?.conversationId ?? null;
  const open = (id: string | null) => {
    setFailure('');
    navigate(location.pathname, { replace: true, state: { conversationId: id } });
  };
  const openNow = useRef(conversationId);
  openNow.current = conversationId;
  const [failure, setFailure] = useState('');
  const addToast = useUIStore((s) => s.addToast);
  const [listKey, setListKey] = useState(0);
  const chatRef = useRef<HTMLDivElement>(null);

  const chat = usePlanner<string, WorkflowPlannerTalk, WorkflowPlannerLine, WorkflowPlannerEvent>({
    conversationId,
    onConversationCreated: (id) => {
      open(id);
      setListKey((key) => key + 1);
    },
    start: startWorkflowPlanner,
    read: getWorkflowPlannerConversation,
    lineOf,
    resultIn,
  });
  useFocusAfterQuestion(chat.running, false, chatRef);
  const focusBox = () => chatRef.current?.querySelector('textarea')?.focus();

  const proposals = useMemo(() => chat.messages.flatMap(({ proposal }) => proposal ?? []), [chat.messages]);
  const latest = proposals[proposals.length - 1];
  /** An older one that was opened. A new proposal takes its place. */
  const [opened, setOpened] = useState<{ proposal: Proposal; latest: Proposal }>();
  const shown = opened && opened.latest === latest ? opened.proposal : latest;

  // Of this very proposal: another one, or the same one read again, has none.
  const [reviewed, setReviewed] = useState<{ of: Proposal; review: Review }>();
  const review = reviewed && reviewed.of === latest ? reviewed.review : NOT_CONFIRMED;

  const latestId = chat.messages.filter(({ proposal }) => proposal).pop()?.id;
  const workflowId = createdFrom(conversationId, latestId);

  const { once, busy } = useOnce();
  const [report, setReport] = useState<ImportBundleResponse | null>(null);

  const create = (proposal: Proposal) => once('create', async () => {
    setFailure('');
    try {
      const file = new File([JSON.stringify(bundleWithPlaces(proposal))], 'import.json', { type: 'application/json' });
      const made = await importBundle(file);
      if (conversationId && latestId && made.workflows[0]) noteCreated(conversationId, latestId, made.workflows[0].new_id);
      setReport(made);
      setReviewed((now) => (now?.of === proposal ? { ...now, review: { ...now.review, isAgain: false } } : now));
    } catch (err) {
      const mayBeThere = mayHaveBegun(err) ? ' It may be there all the same: look under Workflows before you try again.' : '';
      const text = `"${proposal.plan.name}" was not created. ${(err as Error).message}${mayBeThere}`;
      // Another conversation is open meanwhile: there it would be out of place.
      if (openNow.current === conversationId) setFailure(text);
      else addToast(text, 'error');
    }
  });

  const closeReport = () => {
    // The button that opened it is gone.
    document.getElementById(APPROVAL_STATE)?.focus();
    setReport(null);
  };

  const send = () => {
    if (chat.say(chat.input, (text) => text)) setFailure('');
  };
  const doing = chat.progress.filter(({ content }) => content).pop()?.content ?? '';

  const belowAnswer = ({ proposal, problems }: WorkflowPlannerLine) => {
    if (proposal) {
      const isShown = proposal === shown;
      return (
        <button
          type="button"
          aria-pressed={isShown}
          onClick={() => setOpened({ proposal, latest })}
          className={`mt-2 flex w-full items-start gap-2 rounded-md border bg-surface px-3 py-2 text-left text-sm hover:border-ink-muted ${
            isShown ? 'border-accent' : 'border-line-strong'}`}
        >
          <Workflow size={14} aria-hidden className="mt-0.5 shrink-0 text-accent-ink" />
          <span className="min-w-0 break-words">
            Proposal {proposals.indexOf(proposal) + 1}: {proposal.plan.name}, {countOf(proposal)}
            {proposal !== latest && <span className="text-ink-subtle"> (older)</span>}
          </span>
        </button>
      );
    }
    return problems && <Problems problems={problems} />;
  };

  return (
    <div className="flex flex-1 flex-col overflow-y-auto lg:min-h-0 lg:flex-row lg:overflow-hidden">
      <div ref={chatRef} className="flex h-[75dvh] shrink-0 flex-col border-line max-lg:border-b lg:h-full lg:w-80 lg:border-r xl:w-[340px] 2xl:w-[380px]">
        <PlannerSidebar
          activeConversationId={conversationId}
          onSelect={open}
          onNewChat={() => open(null)}
          refreshKey={listKey}
          list={listWorkflowPlannerConversations}
          remove={deleteWorkflowPlannerConversation}
          isOnTop
        />
        <div className="min-h-0 flex-1 p-3">
          <PlannerChat
            chat={chat}
            title="Planner"
            doing={doing}
            onSend={send}
            sendLabel="Send"
            boxLabel={latest ? 'What to change' : 'What the workflow should do'}
            placeholder={latest ? 'Say what to change...' : 'Describe what the workflow should do...'}
            isLarge
            belowAnswer={belowAnswer}
            empty={<Examples onChoose={(text) => { chat.setInput(text); focusBox(); }} />}
          />
        </div>
      </div>

      <div className="flex min-w-0 flex-1 flex-col lg:min-h-0">
        <p role="status" className="sr-only">
          {latest && !chat.running && !chat.loadingHistory && `Proposal ${proposals.length} is ready: ${latest.plan.name}`}
        </p>
        {shown ? (
          <ProposalPanel
            key={proposals.indexOf(shown)}
            proposal={shown}
            number={proposals.indexOf(shown) + 1}
            isLatest={shown === latest}
            onShowLatest={() => setOpened(undefined)}
            review={review}
            workflowId={workflowId}
            onReview={(change) => setReviewed({ of: latest, review: { ...review, ...change } })}
            isPlanning={chat.running}
            onAskForChange={focusBox}
            onDownload={() => downloadBundleAsFile(bundleWithPlaces(shown), fileNameOf(shown.plan.name))}
            onCreate={() => void create(shown)}
            isCreating={busy.has('create')}
            failure={failure}
          />
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center gap-2 p-8 text-center">
            <Workflow size={28} aria-hidden className="text-ink-subtle" />
            <p className="max-w-[45ch] text-sm text-ink-muted">
              The workflow appears here as a diagram, with a reason for each step. Nothing is created before you approve it.
            </p>
            <SaveError text={failure} />
          </div>
        )}
      </div>

      <ImportReportModal open={report !== null} onClose={closeReport} report={report} canOpen />
    </div>
  );
}

function Examples({ onChoose }: { onChoose: (text: string) => void }) {
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-muted">Say in your own words what should happen, and you get a workflow to look at.</p>
      <p className="text-xs font-medium text-ink-subtle">For example</p>
      {EXAMPLES.map((text) => (
        <button
          key={text}
          type="button"
          onClick={() => onChoose(text)}
          className="block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-left text-sm text-ink hover:border-ink-muted hover:bg-surface-sunken"
        >
          {text}
        </button>
      ))}
    </div>
  );
}

/** Why no workflow came of it, and how to go on. */
function Problems({ problems }: { problems: string[] }) {
  return (
    <div className="mt-2 border-t border-line pt-2 text-sm text-ink">
      {problems.length > 0 && (
        <>
          <p className="font-medium">What did not work:</p>
          <ul className="mb-2 mt-1 list-disc space-y-1 pl-4 marker:text-ink-subtle">
            {problems.map((problem, index) => <li key={index} className="break-words">{problem}</li>)}
          </ul>
        </>
      )}
      <p className="text-ink-muted">Describe it differently, for example with fewer steps, or say which tool to use.</p>
    </div>
  );
}
