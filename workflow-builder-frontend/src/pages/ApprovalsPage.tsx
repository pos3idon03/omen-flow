import { useCallback, useEffect, useId, useRef, useState, type ReactNode, type RefObject } from 'react';
import { AlertTriangle, Check, Loader2, RefreshCw, X } from 'lucide-react';
import { listApprovals, resolveApproval } from '../api/approvals';
import ActionArguments, { VisibleText } from '../components/shared/ActionArguments';
import ChatMarkdown from '../components/shared/ChatMarkdown';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import Input from '../components/shared/Input';
import { useUIStore } from '../stores/uiStore';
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

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString() : '';
}

function whoAnswers(approval: Approval): string {
  if (approval.operational_role_name) return `A member of ${approval.operational_role_name} answers this.`;
  return approval.operational_role_id
    ? 'A member of the chosen role answers this.'
    : 'Anyone with the Builder role can answer this.';
}

/** What the reviewer decides about. For a guarded tool that is what will run, not a text about it. */
function Request({ approval, deciding }: { approval: Approval; deciding: boolean }) {
  const { metadata, description } = approval;
  if (metadata?.action_type !== 'guard') {
    return description ? (
      <div className="max-h-72 overflow-y-auto text-sm text-spotify-silver">
        <ChatMarkdown untrusted content={description} />
      </div>
    ) : null;
  }
  const args = metadata.content_preview?.args;
  return (
    <div className="space-y-2">
      {metadata.tool_name && (
        <p className="text-xs text-spotify-silver">
          Tool: <code className="font-mono text-spotify-white"><VisibleText text={metadata.tool_name} /></code>
        </p>
      )}
      {args ? (
        <ActionArguments args={args} preview={!deciding} />
      ) : (
        <p className="whitespace-pre-wrap break-words text-sm text-spotify-white"><VisibleText text={description} /></p>
      )}
    </div>
  );
}

interface ApprovalCardProps {
  approval: Approval;
  /** This person asked for it, so somebody else answers. */
  asked?: boolean;
  children?: ReactNode;
}

function ApprovalCard({ approval, asked, children }: ApprovalCardProps) {
  const status = STATUS[approval.status];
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
      {approval.metadata?.note && (
        <div
          role="note"
          aria-label="Warning"
          className="flex items-start gap-2 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-sm text-spotify-white"
        >
          <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-600" aria-hidden />
          <p className="min-w-0 whitespace-pre-wrap break-words">
            <span className="font-semibold">Warning: </span>
            <VisibleText text={approval.metadata.note} />
          </p>
        </div>
      )}
      <Request approval={approval} deciding={!!children} />
      {asked && <p className="text-sm text-spotify-white">{whoAnswers(approval)}</p>}
      {children}
    </li>
  );
}

interface AnswerFormProps {
  /** The server does not let it be approved, because nobody could read all of it. */
  tooLong: boolean;
  onAnswer: (decision: ApprovalDecision, feedback?: string) => Promise<void>;
}

function AnswerForm({ tooLong, onAnswer }: AnswerFormProps) {
  const commentId = useId();
  const tooLongId = useId();
  const [feedback, setFeedback] = useState('');
  const [sending, setSending] = useState(false);

  const answer = async (decision: ApprovalDecision) => {
    setSending(true);
    await onAnswer(decision, feedback.trim() || undefined);
    setSending(false);
  };

  return (
    <div className="space-y-3">
      {tooLong && (
        <p id={tooLongId} className="text-sm font-medium text-spotify-white">
          This action is too long to be shown in full, so it cannot be approved. Reject it and ask for a shorter one.
        </p>
      )}
      <Input
        id={commentId}
        label="Comment (optional)"
        value={feedback}
        onChange={(e) => setFeedback(e.target.value)}
        disabled={sending}
      />
      <div className="flex gap-2">
        <Button
          size="sm"
          onClick={() => answer('approved')}
          disabled={sending || tooLong}
          aria-describedby={tooLong ? tooLongId : undefined}
        >
          <Check size={14} /> Approve
        </Button>
        <Button size="sm" variant="danger" onClick={() => answer('rejected')} disabled={sending}>
          <X size={14} /> Reject
        </Button>
      </div>
    </div>
  );
}

interface SectionProps {
  title: string;
  items: Approval[];
  empty: string;
  asked?: boolean;
  form?: (approval: Approval) => ReactNode;
  headingRef?: RefObject<HTMLHeadingElement>;
}

function Section({ title, items, empty, asked, form, headingRef }: SectionProps) {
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
          {items.map((a) => <ApprovalCard key={a.id} approval={a} asked={asked}>{form?.(a)}</ApprovalCard>)}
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
      addToast(decision === 'approved' ? 'Approved' : 'Rejected', 'success');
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
                form={(a) => (
                  <AnswerForm
                    tooLong={a.metadata?.content_preview?.too_long === true}
                    onAnswer={(decision, feedback) => answer(a, decision, feedback)}
                  />
                )}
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
