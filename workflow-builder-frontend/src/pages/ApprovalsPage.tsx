import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2, RefreshCw } from 'lucide-react';
import { listApprovals, resolveApproval } from '../api/approvals';
import ApprovalColumn from '../components/approvals/ApprovalColumn';
import ApprovalDetailModal from '../components/approvals/ApprovalDetailModal';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import { useUIStore } from '../stores/uiStore';
import { isToolFailure } from '../utils/actionReview';
import { isExpired } from '../utils/closedQuestion';
import type { Approval, ApprovalDecision, ApprovalLists } from '../types/approval';

const REFRESH_MS = 15_000;

export default function ApprovalsPage() {
  const addToast = useUIStore((s) => s.addToast);
  const [lists, setLists] = useState<ApprovalLists | null>(null);
  const [loadError, setLoadError] = useState('');
  const [selected, setSelected] = useState<Approval | null>(null);
  const [refusal, setRefusal] = useState('');
  const [answers, setAnswers] = useState(0);

  const toGiveRef = useRef<HTMLHeadingElement>(null);
  /** The request in the open dialog, for an answer that comes back later. */
  const openId = useRef<string | null>(null);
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

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(true), REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const select = (approval: Approval | null) => {
    openId.current = approval?.id ?? null;
    setRefusal('');
    setSelected(approval);
  };

  // After an answer the card goes to another column.
  useEffect(() => {
    if (answers && !openId.current) toGiveRef.current?.focus();
  }, [answers]);

  // A closed dialog gives the focus back to its card, which can be gone by now.
  const wasOpen = useRef(false);
  useEffect(() => {
    if (wasOpen.current && !selected && document.activeElement === document.body) toGiveRef.current?.focus();
    wasOpen.current = !!selected;
  }, [selected]);

  const answer = async (approval: Approval, decision: ApprovalDecision, feedback?: string) => {
    setRefusal('');
    try {
      await resolveApproval(approval.id, decision, feedback);
    } catch (err) {
      const reason = (err as Error).message || 'The answer could not be sent.';
      if (openId.current === approval.id) setRefusal(reason);
      else addToast(`${approval.title}: ${reason}`, 'error');
      // Somebody else may have answered, or the question was closed.
      await load();
      return;
    }
    const done = decision === 'approved' ? 'Approved' : 'Rejected';
    addToast(isToolFailure(approval.metadata) ? 'Answered' : done, 'success');
    if (openId.current === approval.id) select(null);
    await load();
    setAnswers((n) => n + 1);
  };

  const all = lists ? [...lists.to_give, ...lists.to_receive, ...lists.done] : [];
  // Somebody else can answer or close it while it is open: then it is in another list.
  const shown = selected && (all.find((a) => a.id === selected.id) ?? selected);
  const isAsked = !!shown && !!lists?.to_receive.some((a) => a.id === shown.id);
  const done = (status: ApprovalDecision) => lists?.done.filter((a) => a.status === status && !isExpired(a)) ?? [];

  return (
    <>
      <TopBar title="Approvals">
        <Button size="sm" variant="ghost" onClick={() => void load()} title="Refresh" aria-label="Refresh">
          <RefreshCw size={14} aria-hidden />
        </Button>
      </TopBar>

      <div className="flex min-h-0 flex-1 flex-col gap-4 p-4 md:p-6">
        {loadError && (
          <div
            role="alert"
            className="flex shrink-0 flex-wrap items-center justify-between gap-3 rounded-lg border border-danger/40 bg-danger-soft p-4"
          >
            <p className="min-w-0 break-words text-sm text-danger">
              {lists ? `This list may be out of date. ${loadError}` : loadError}
            </p>
            <Button size="sm" variant="secondary" onClick={() => void load()}>Try again</Button>
          </div>
        )}

        {!lists && !loadError && (
          <p role="status" className="flex items-center gap-2 text-sm text-ink-muted">
            <Loader2 size={16} className="animate-spin text-accent-ink motion-reduce:animate-none" aria-hidden />
            Loading approvals...
          </p>
        )}

        {lists && (
          <div
            role="group"
            aria-label="Approvals by state"
            tabIndex={0}
            className="flex min-h-0 flex-1 gap-6 overflow-x-auto rounded-lg pb-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-focus"
          >
            <ApprovalColumn
              title="To Give"
              approvals={lists.to_give}
              empty="Nothing waits for you."
              canAnswer
              onOpen={select}
              headingRef={toGiveRef}
            />
            <ApprovalColumn
              title="To Receive"
              approvals={lists.to_receive}
              empty="Nothing you asked for waits for a reviewer."
              onOpen={select}
            />
            <ApprovalColumn title="Approved" approvals={done('approved')} empty="Nothing approved yet." onOpen={select} />
            <ApprovalColumn title="Rejected" approvals={done('rejected')} empty="Nothing rejected yet." onOpen={select} />
            <ApprovalColumn title="Expired" approvals={lists.done.filter(isExpired)} empty="Nothing expired yet." onOpen={select} />
          </div>
        )}
      </div>

      {shown && (
        <ApprovalDetailModal
          key={shown.id}
          approval={shown}
          refusal={refusal}
          onClose={() => select(null)}
          onAnswer={isAsked ? undefined : (decision, feedback) => answer(shown, decision, feedback)}
        />
      )}
    </>
  );
}
