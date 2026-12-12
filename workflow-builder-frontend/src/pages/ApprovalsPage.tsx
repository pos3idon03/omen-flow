import { useCallback, useEffect, useId, useState, type ReactNode } from 'react';
import { Check, Loader2, RefreshCw, X } from 'lucide-react';
import { listApprovals, resolveApproval } from '../api/approvals';
import ChatMarkdown from '../components/shared/ChatMarkdown';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import Input from '../components/shared/Input';
import { useUIStore } from '../stores/uiStore';
import type { Approval, ApprovalDecision, ApprovalLists, ApprovalStatus } from '../types/approval';

const REFRESH_MS = 15_000;

const STATUS: Record<ApprovalStatus, { label: string; className: string }> = {
  pending: { label: 'Waiting', className: 'bg-spotify-yellow/20 text-spotify-yellow' },
  approved: { label: 'Approved', className: 'bg-spotify-green/20 text-spotify-green' },
  rejected: { label: 'Rejected', className: 'bg-spotify-red/20 text-spotify-red' },
  superseded: { label: 'Out of date', className: 'bg-spotify-silver/20 text-spotify-silver' },
};

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString() : '';
}

function ApprovalCard({ approval, children }: { approval: Approval; children?: ReactNode }) {
  const status = STATUS[approval.status];
  const facts = [
    approval.workflow_name,
    approval.requested_by_name && `Asked by ${approval.requested_by_name}`,
    approval.operational_role_name && `Reviewer: ${approval.operational_role_name}`,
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
      {approval.description && (
        <div className="max-h-72 overflow-y-auto text-sm text-spotify-silver">
          <ChatMarkdown content={approval.description} />
        </div>
      )}
      {children}
    </li>
  );
}

function AnswerForm({ onAnswer }: { onAnswer: (decision: ApprovalDecision, feedback?: string) => Promise<void> }) {
  const [feedback, setFeedback] = useState('');
  const [sending, setSending] = useState(false);

  const answer = async (decision: ApprovalDecision) => {
    setSending(true);
    await onAnswer(decision, feedback.trim() || undefined);
    setSending(false);
  };

  return (
    <div className="space-y-3">
      <Input
        label="Comment (optional)"
        value={feedback}
        onChange={(e) => setFeedback(e.target.value)}
        disabled={sending}
      />
      <div className="flex gap-2">
        <Button size="sm" onClick={() => answer('approved')} disabled={sending}>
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
  form?: (approval: Approval) => ReactNode;
}

function Section({ title, items, empty, form }: SectionProps) {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="mb-3 text-base font-semibold text-spotify-white">{title}</h2>
      {items.length === 0 ? (
        <p className="text-sm text-spotify-silver">{empty}</p>
      ) : (
        <ul className="space-y-3">
          {items.map((a) => <ApprovalCard key={a.id} approval={a}>{form?.(a)}</ApprovalCard>)}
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

  const load = useCallback(async () => {
    try {
      setLists(await listApprovals());
      setLoadError('');
    } catch (err) {
      setLoadError((err as Error).message);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = setInterval(() => {
      // Looks again quietly: what is on the screen stays when this fails.
      listApprovals().then(setLists, () => {});
    }, REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const answer = async (approval: Approval, decision: ApprovalDecision, feedback?: string) => {
    setRefusal('');
    try {
      await resolveApproval(approval.id, decision, feedback);
      addToast(decision === 'approved' ? 'Approved' : 'Rejected', 'success');
    } catch (err) {
      setRefusal(`${approval.title}: ${(err as Error).message}`);
    }
    await load();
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
          {[refusal, loadError].filter(Boolean).map((text) => (
            <div
              key={text}
              role="alert"
              className="flex items-center justify-between gap-3 rounded-lg border border-spotify-red/30 bg-spotify-red/10 p-4"
            >
              <p className="text-sm text-spotify-red">{text}</p>
              {text === loadError && (
                <Button size="sm" variant="secondary" onClick={() => void load()}>Try again</Button>
              )}
            </div>
          ))}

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
                form={(a) => <AnswerForm onAnswer={(decision, feedback) => answer(a, decision, feedback)} />}
              />
              <Section title="You asked for" items={lists.to_receive} empty="Nothing you asked for waits for a reviewer." />
              <Section title="Done" items={lists.done} empty="No answers yet." />
            </>
          )}
        </div>
      </div>
    </>
  );
}
