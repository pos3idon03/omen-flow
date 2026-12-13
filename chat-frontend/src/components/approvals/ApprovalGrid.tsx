import { useEffect, useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { useApprovalStore } from '../../stores/approvalStore';
import { useUIStore } from '../../stores/uiStore';
import Button from '../shared/Button';
import ApprovalColumn from './ApprovalColumn';

const REFRESH_INTERVAL_MS = 30_000;

export default function ApprovalGrid() {
  const fetchApprovals = useApprovalStore((s) => s.fetchApprovals);
  const toGive = useApprovalStore((s) => s.toGive);
  const toReceive = useApprovalStore((s) => s.toReceive);
  const done = useApprovalStore((s) => s.done);
  const loading = useApprovalStore((s) => s.loading);
  const error = useApprovalStore((s) => s.error);
  const isMobile = useUIStore((s) => s.isMobile);

  const [expandedSections, setExpandedSections] = useState<Set<string>>(new Set(['To Give']));

  const toggleSection = (title: string) => {
    setExpandedSections((prev) => {
      const next = new Set(prev);
      if (next.has(title)) next.delete(title);
      else next.add(title);
      return next;
    });
  };

  useEffect(() => {
    const refresh = () => {
      fetchApprovals();
    };
    const refreshOnVisible = () => {
      if (document.visibilityState === 'visible') {
        refresh();
      }
    };
    const refreshOnFocus = () => refresh();

    refresh();
    const interval = setInterval(() => {
      refresh();
    }, REFRESH_INTERVAL_MS);

    document.addEventListener('visibilitychange', refreshOnVisible);
    window.addEventListener('focus', refreshOnFocus);

    return () => {
      clearInterval(interval);
      document.removeEventListener('visibilitychange', refreshOnVisible);
      window.removeEventListener('focus', refreshOnFocus);
    };
  }, [fetchApprovals]);

  const approved = done.filter((a) => a.status === 'approved');
  const rejected = done.filter((a) => a.status === 'rejected');
  const closed = done.filter((a) => a.status === 'superseded');
  const isEmpty = toGive.length + toReceive.length + done.length === 0;

  if (loading && isEmpty) {
    return (
      <div role="status" className="flex items-center justify-center h-full">
        <p className="text-sm text-spotify-silver">Loading approvals...</p>
      </div>
    );
  }

  // A refresh that fails leaves the list on the screen.
  const alert = error && (
    <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-spotify-red/30 bg-spotify-red/10 p-3">
      <p className="min-w-0 break-words text-sm text-spotify-red">
        {!isEmpty && 'This list may be out of date. '}<span>{error}</span>
      </p>
      <Button size="sm" variant="secondary" onClick={() => void fetchApprovals()}>Try again</Button>
    </div>
  );
  if (error && isEmpty) return <>{alert}</>;

  const categories = [
    { title: 'To Give', approvals: toGive, showActions: true },
    { title: 'To Receive', approvals: toReceive, showActions: false },
    { title: 'Approved', approvals: approved, showActions: false },
    { title: 'Rejected', approvals: rejected, showActions: false },
    { title: 'Closed', approvals: closed, showActions: false },
  ];

  if (isMobile) {
    return (
      <div className="flex-1 min-h-0 overflow-y-auto pb-2 space-y-2">
        {alert}
        {categories.map(({ title, approvals, showActions }) => {
          const isExpanded = expandedSections.has(title);
          return (
            <div key={title} className="bg-spotify-darkgray/50 rounded-xl overflow-hidden">
              <button
                type="button"
                onClick={() => toggleSection(title)}
                aria-expanded={isExpanded}
                className="w-full flex items-center justify-between px-4 py-3 text-sm font-semibold text-spotify-white"
              >
                <span>
                  {title}
                  <span className="ml-2 text-xs text-spotify-lightgray font-normal">
                    ({approvals.length})
                  </span>
                </span>
                {isExpanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
              </button>
              {isExpanded && (
                <div className="px-4 pb-4">
                  <ApprovalColumn title={title} approvals={approvals} showActions={showActions} hideTitle />
                </div>
              )}
            </div>
          );
        })}
      </div>
    );
  }

  const minColWidth = 340;

  return (
    <>
    {alert}
    <div className="flex-1 min-h-0 overflow-x-auto pb-2 approval-scroll">
      <div
        className="flex gap-6 h-full"
        style={{ minWidth: `${categories.length * minColWidth + (categories.length - 1) * 24}px` }}
      >
        {categories.map(({ title, approvals, showActions }) => (
          <div
            key={title}
            className="bg-spotify-darkgray/50 rounded-xl p-5 min-h-0 overflow-hidden flex-1"
            style={{ minWidth: `${minColWidth}px` }}
          >
            <ApprovalColumn title={title} approvals={approvals} showActions={showActions} />
          </div>
        ))}
      </div>
    </div>
    </>
  );
}
