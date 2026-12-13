import { useCallback, useEffect, useId, useRef, useState, type RefObject } from 'react';
import { Loader2, RefreshCw } from 'lucide-react';
import { listApprovals, resolveApproval } from '../api/approvals';
import { VisibleText } from '../components/shared/ActionArguments';
import ActionReview from '../components/shared/ActionReview';
import ChatMarkdown from '../components/shared/ChatMarkdown';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import { useUIStore } from '../stores/uiStore';
import { isToolFailure } from '../utils/actionReview';
import { closedReason } from '../utils/closedQuestion';
import type { Approval, ApprovalDecision, ApprovalLists, ApprovalStatus } from '../types/approval';

const REFRESH_MS = 15_000;
const ALERT =
  'flex items-center justify-between gap-3 rounded-lg border border-spotify-red/30 bg-spotify-red/10 p-4';

const STATUS: Record<ApprovalStatus, { label: string; className: string }> = {
  pending: { label: 'Waiting', className: 'bg-spotify-yellow/20 text-spotify-yellow' },
  approved: { label: 'Approved', className: 'bg-spotify-green/20 text-spotify-green' },
  rejected: { label: 'Rejected', className: 'bg-spotify-red/20 text-spotify-red' },
  superseded: { label: 'Closed', className: 'bg-spotify-silver/20 text-spotify-silver' },
};

/** Advice about a failing tool approves and rejects nothing. */
const ANSWERED = { label: 'Answered', className: 'bg-spotify-silver/20 text-spotify-silver' };

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString() : '';
}

function whoAnswers(approval: Approval): string {
  if (approval.operational_role_name) return `A member of ${approval.operational_role_name} answers this.`;
  return approval.operational_role_id
    ? 'A member of the chosen role answers this.'
    : 'Anyone with the Builder role can answer this.';
}

/** The text about a request, for what `ActionReview` does not show in its own way. */
function Description({ approval }: { approval: Approval }) {
  const { metadata } = approval;
  // The server puts the warning before the description too, and it has a place of its own here.
  const before = metadata?.note ? `${metadata.note}\n\n` : '';
  const text = before && approval.description.startsWith(before)
    ? approval.description.slice(before.length)
    : approval.description;
  if (!text) return null;
  if (metadata?.action_type === 'guard') {
    return <p className="whitespace-pre-wrap break-words text-sm text-spotify-white"><VisibleText text={text} /></p>;
  }
  return (
    <div className="max-h-72 overflow-y-auto text-sm text-spotify-silver">
      <ChatMarkdown untrusted content={text} />
    </div>
  );
}

interface ApprovalCardProps {
  approval: Approval;
  /** This person asked for it, so somebody else answers. */
  asked?: boolean;
  /** Set when the person here decides. */
  onAnswer?: (decision: ApprovalDecision, feedback?: string) => Promise<void>;
}

function ApprovalCard({ approval, asked, onAnswer }: ApprovalCardProps) {
  const answered = approval.status === 'approved' || approval.status === 'rejected';
  const status = answered && isToolFailure(approval.metadata) ? ANSWERED : STATUS[approval.status];
  const facts = [
    approval.workflow_name,
    approval.requested_by_name && `Asked by ${approval.requested_by_name}`,
    !asked && approval.operational_role_name && `Reviewer: ${approval.operational_role_name}`,
    when(approval.resolved_at ?? approval.created_at),
  ].filter(Boolean);

  return (
    <li className="rounded-lg border border-spotify-gray bg-spotify-darkgray p-4 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-spotify-white break-words">{approval.title}</h3>
          <p className="mt-0.5 text-xs text-spotify-silver">{facts.join(' · ')}</p>
        </div>
        <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${status.className}`}>
          {status.label}
        </span>
      </div>
      {approval.status === 'superseded' && (
        <p className="text-sm text-spotify-white">{closedReason(approval)}</p>
      )}
      <ActionReview
        metadata={approval.metadata}
        fallback={<Description approval={approval} />}
        onAnswer={onAnswer}
      />
      {asked && <p className="text-sm text-spotify-white">{whoAnswers(approval)}</p>}
    </li>
  );
}

interface SectionProps {
  title: string;
  items: Approval[];
  empty: string;
  asked?: boolean;
  onAnswer?: (approval: Approval, decision: ApprovalDecision, feedback?: string) => Promise<void>;
  headingRef?: RefObject<HTMLHeadingElement>;
}

function Section({ title, items, empty, asked, onAnswer, headingRef }: SectionProps) {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <h2
        id={id}
        ref={headingRef}
        tabIndex={headingRef && -1}
        className="mb-3 rounded text-base font-semibold text-spotify-white focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
      >
        {title}
      </h2>
      {items.length === 0 ? (
        <p className="text-sm text-spotify-silver">{empty}</p>
      ) : (
        <ul className="space-y-3">
          {items.map((a) => (
            <ApprovalCard
              key={a.id}
              approval={a}
              asked={asked}
              onAnswer={onAnswer && ((decision, feedback) => onAnswer(a, decision, feedback))}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

export default function ApprovalsPage() {
  const addToast = useUIStore((s) => s.addToast);
  const [lists, setLists] = useState<ApprovalLists | null>(null);
  const [loadError, setLoadError] = useState('');
  const [refusal, setRefusal] = useState('');

  const refusalRef = useRef<HTMLDivElement>(null);
  const waitingRef = useRef<HTMLHeadingElement>(null);
  const request = useRef(0);
  const failures = useRef(0);

  /** A quiet load keeps its first failure to itself: what is on the screen stays. */
  const load = useCallback(async (quiet = false) => {
    request.current += 1;
    const mine = request.current;
    try {
      const next = await listApprovals();
      if (mine !== request.current) return;
      failures.current = 0;
      setLists(next);
      setLoadError('');
    } catch (err) {
      if (mine !== request.current) return;
      failures.current += 1;
      if (!quiet || failures.current > 1) setLoadError((err as Error).message);
    }
  }, []);

  // The card with the buttons can be gone now, and the focus with it.
  useEffect(() => {
    if (refusal) refusalRef.current?.focus();
  }, [refusal]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(true), REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const answer = async (approval: Approval, decision: ApprovalDecision, feedback?: string) => {
    setRefusal('');
    try {
      await resolveApproval(approval.id, decision, feedback);
      const done = decision === 'approved' ? 'Approved' : 'Rejected';
      addToast(isToolFailure(approval.metadata) ? 'Answered' : done, 'success');
    } catch (err) {
      setRefusal(`${approval.title}: ${(err as Error).message}`);
      await load();
      return;
    }
    await load();
    waitingRef.current?.focus();
  };

  return (
    <>
      <TopBar title="Approvals">
        <Button size="sm" variant="ghost" onClick={() => void load()} title="Refresh">
          <RefreshCw size={14} />
        </Button>
      </TopBar>

      <div className="flex-1 overflow-y-auto p-6">
        <div className="max-w-3xl space-y-8">
          {refusal && (
            <div ref={refusalRef} role="alert" tabIndex={-1} className={`${ALERT} focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-red`}>
              <p className="text-sm text-spotify-red">{refusal}</p>
            </div>
          )}
          {loadError && (
            <div role="alert" className={ALERT}>
              <p className="text-sm text-spotify-red">
                {lists ? `This list may be out of date. ${loadError}` : loadError}
              </p>
              <Button size="sm" variant="secondary" onClick={() => void load()}>Try again</Button>
            </div>
          )}

          {!lists && !loadError && (
            <p role="status" className="flex items-center gap-2 text-sm text-spotify-silver">
              <Loader2 size={16} className="animate-spin text-spotify-green" /> Loading approvals...
            </p>
          )}

          {lists && (
            <>
              <Section
                title="Waiting for you"
                items={lists.to_give}
                empty="Nothing waits for you."
                headingRef={waitingRef}
                onAnswer={answer}
              />
              <Section
                title="You asked for"
                items={lists.to_receive}
                empty="Nothing you asked for waits for a reviewer."
                asked
              />
              <Section title="Done" items={lists.done} empty="No answers yet." />
            </>
          )}
        </div>
      </div>
    </>
  );
}
