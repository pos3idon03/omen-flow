import { useMemo, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, Download, History, Loader2, Plus } from 'lucide-react';
import Button from '../shared/Button';
import SaveError from '../shared/SaveError';
import type { Claim, Proposal } from '../../types/workflowPlanner';
import { firstPress } from '../../utils/firstPress';
import { drawProposal, stepsOf } from '../../utils/proposal';
import ProposalDiagram from './ProposalDiagram';
import ProposalSteps from './ProposalSteps';

/** The id of the line that says how far the approval is. */
export const APPROVAL_STATE = 'approval-state';

/** What the person has said about a proposal. It is on this page only. */
export interface Review {
  /** The indexes of the claims that were confirmed. */
  confirmed: ReadonlySet<number>;
  approved: boolean;
  /** Wants another workflow, although one was made from it. */
  isAgain?: boolean;
}

interface ProposalPanelProps {
  proposal: Proposal;
  number: number;
  /** Only the latest one can be approved. */
  isLatest: boolean;
  onShowLatest: () => void;
  review: Review;
  /** The workflow that was made from it. */
  workflowId?: string;
  onReview: (change: Partial<Review>) => void;
  /** The planner is at work, so nothing can be written to it. */
  isPlanning: boolean;
  onAskForChange: () => void;
  onDownload: () => void;
  onCreate: () => void;
  isCreating: boolean;
  /** Why it was not created. */
  failure: string;
}

const claimText = ({ step, tools, text }: Claim) => text ?? `I confirm that '${step}' only reads with ${tools.join(' and ')}.`;

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="border-t border-line px-4 py-4">
      <h3 className="mb-2 text-sm font-semibold text-ink">{title}</h3>
      {children}
    </div>
  );
}

/** One proposal: its diagram, its steps in words, what is left to do, and the approval. */
export default function ProposalPanel({
  proposal, number, isLatest, onShowLatest, review, workflowId, onReview, isPlanning, onAskForChange, onDownload, onCreate, isCreating,
  failure,
}: ProposalPanelProps) {
  const [selected, setSelected] = useState<string | null>(null);
  const drawn = useMemo(() => drawProposal(proposal), [proposal]);
  const steps = useMemo(() => stepsOf(proposal), [proposal]);
  const { plan, claims, notes, models } = proposal;
  const { confirmed, approved, isAgain } = review;
  const canApprove = claims.every((_, index) => confirmed.has(index));

  const isDone = !!workflowId && !isAgain;
  const outcome = useRef<HTMLParagraphElement>(null);
  /** The button that was pressed goes. Not to the next one: a key that is held down would press it. */
  const change = (to: Partial<Review>) => {
    outcome.current?.focus();
    onReview(to);
  };

  const toggle = (index: number) => {
    const next = new Set(confirmed);
    if (!next.delete(index)) next.add(index);
    onReview({ confirmed: next, approved: false });
  };

  let said = 'Nothing is created before you approve.';
  if (!canApprove) said = 'To approve, tick each box under "Please confirm".';
  if (approved) said = 'Approved. Download it, or create the workflow now.';
  if (isAgain) said = `${said} This makes a second workflow.`;
  if (isDone) said = 'You have created a workflow from this proposal.';

  return (
    <section aria-labelledby="proposal-name" className="flex min-w-0 flex-1 flex-col lg:min-h-0">
      <div className="border-b border-line bg-surface px-4 py-3">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h2 id="proposal-name" className="min-w-0 break-words text-base font-semibold text-ink">{plan.name}</h2>
          <span className="text-xs text-ink-subtle">Proposal {number}</span>
        </div>
        <p className="mt-0.5 max-w-[75ch] break-words text-sm text-ink-muted">{plan.description}</p>
      </div>

      {!isLatest && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-warning-soft px-4 py-2 text-sm text-warning">
          <History size={16} aria-hidden className="shrink-0" />
          <p className="flex-1">This is an older proposal. Only the latest one can be approved.</p>
          <Button size="sm" variant="secondary" onClick={onShowLatest}>Show the latest</Button>
        </div>
      )}

      <div className="flex flex-col lg:min-h-0 lg:flex-1 xl:flex-row">
        <div className="h-80 shrink-0 border-b border-line lg:h-1/2 xl:h-full xl:min-w-0 xl:flex-1 xl:border-b-0 xl:border-r">
          <ProposalDiagram {...drawn} selected={selected} onSelect={setSelected} />
        </div>
        <div className="bg-surface lg:min-h-0 lg:flex-1 lg:overflow-y-auto xl:w-[320px] xl:flex-none 2xl:w-[420px]">
          <h3 className="px-4 pt-4 text-sm font-semibold text-ink">Steps</h3>
          <ProposalSteps steps={steps} models={models ?? []} drawn={drawn} selected={selected} onSelect={setSelected} />
          {notes.length > 0 && (
            <Part title="What you do afterwards">
              <ul className="list-disc space-y-1.5 pl-4 text-sm text-ink-muted marker:text-ink-subtle">
                {notes.map((note, index) => <li key={index} className="break-words">{note}</li>)}
              </ul>
            </Part>
          )}
          {isLatest && claims.length > 0 && (
            <Part title="Please confirm">
              <p className="mb-2 text-sm text-ink-muted">Nobody but you can know this. If it is not true, ask for a change.</p>
              {claims.map((claim, index) => (
                <label key={index} className="flex cursor-pointer items-start gap-2 py-1.5 text-sm text-ink">
                  <input
                    type="checkbox"
                    checked={confirmed.has(index)}
                    onChange={() => toggle(index)}
                    className="mt-0.5 h-4 w-4 shrink-0 accent-accent"
                  />
                  <span className="min-w-0 break-words">{claimText(claim)}</span>
                </label>
              ))}
            </Part>
          )}
        </div>
      </div>

      <div className="sticky bottom-0">
        {failure && <div className="border-t border-line bg-danger-soft px-4 py-2"><SaveError text={failure} /></div>}
        {isLatest && (
          <div className="flex flex-wrap items-center gap-2 border-t border-line bg-surface px-4 py-3">
            {!approved && !isDone && (
              <p className="basis-full text-xs text-ink-subtle">
                You also approve the instructions of the steps. Open each step above to read them.
              </p>
            )}
            {isDone && (
              <p className="basis-full text-xs text-ink-subtle">To change it later, open it in the editor and press Change with AI.</p>
            )}
            <p ref={outcome} id={APPROVAL_STATE} role="status" tabIndex={-1} className="flex min-w-0 flex-1 basis-full items-center gap-1.5 sm:basis-48 text-sm text-ink-muted">
              {(approved || isDone) && <CheckCircle2 size={16} aria-hidden className="shrink-0 text-success" />}
              {said}
            </p>
            <Button variant={approved || isDone ? 'ghost' : 'secondary'} onClick={onAskForChange} disabled={isPlanning}>Ask for a change</Button>
            {approved && (
              <Button variant="secondary" onClick={onDownload}><Download size={14} aria-hidden /> Download JSON</Button>
            )}
            {isDone && (
              <>
                <Button variant="secondary" onClick={() => change({ approved: false, isAgain: true })}>Create it again</Button>
                <Link to={`/workflows/${workflowId}`} className="btn btn-primary btn-md">Open in the editor</Link>
              </>
            )}
            {!isDone && !approved && (
              <Button onClick={() => change({ approved: true })} disabled={!canApprove} aria-describedby={APPROVAL_STATE}>
                <CheckCircle2 size={14} aria-hidden /> Approve
              </Button>
            )}
            {!isDone && approved && (
              // Not for the second press of a double click on Approve, which stood here. Not `disabled`: it would lose the focus.
              <Button onClick={firstPress(onCreate)} aria-disabled={isCreating}>
                {isCreating
                  ? <Loader2 size={14} aria-hidden className="animate-spin motion-reduce:animate-none" />
                  : <Plus size={14} aria-hidden />}
                {isCreating ? 'Creating…' : 'Create workflow'}
              </Button>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
