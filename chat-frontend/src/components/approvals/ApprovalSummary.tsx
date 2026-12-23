import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, ChevronDown, Send, Inbox, CheckCircle2, TimerOff, XCircle } from 'lucide-react';
import type { ElementType } from 'react';
import { useApprovalStore } from '../../stores/approvalStore';
import { isExpired } from '../../utils/closedQuestion';
import { filterLast7Days } from '../../utils/dateFilters';
import ApprovalColumn from './ApprovalColumn';

const REFRESH_INTERVAL_MS = 30_000;

type SectionKey = 'toGive' | 'toReceive' | 'approved' | 'rejected' | 'expired';

interface SectionConfig {
  key: SectionKey;
  title: string;
  emptyText: string;
  showActions: boolean;
  headerBg: string;
  icon: ElementType;
}

const SECTIONS: SectionConfig[] = [
  { key: 'toGive', title: 'To Give', emptyText: 'Nothing to approve', showActions: true, headerBg: 'bg-warning-soft', icon: Send },
  { key: 'toReceive', title: 'To Receive', emptyText: 'No pending requests', showActions: false, headerBg: 'bg-warning-soft', icon: Inbox },
  { key: 'approved', title: 'Approved', emptyText: 'No approved items', showActions: false, headerBg: 'bg-success-soft', icon: CheckCircle2 },
  { key: 'rejected', title: 'Rejected', emptyText: 'No rejected items', showActions: false, headerBg: 'bg-danger-soft', icon: XCircle },
  { key: 'expired', title: 'Expired', emptyText: 'No expired items', showActions: false, headerBg: 'bg-surface-sunken/50', icon: TimerOff },
];

export default function ApprovalSummary() {
  const navigate = useNavigate();
  const fetchApprovals = useApprovalStore((s) => s.fetchApprovals);
  const toGive = useApprovalStore((s) => s.toGive);
  const toReceive = useApprovalStore((s) => s.toReceive);
  const done = useApprovalStore((s) => s.done);

  const [openSection, setOpenSection] = useState<SectionKey | null>(null);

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

  const approved = useMemo(
    () => filterLast7Days(done.filter((a) => a.status === 'approved')),
    [done],
  );
  const rejected = useMemo(
    () => filterLast7Days(done.filter((a) => a.status === 'rejected' && !isExpired(a))),
    [done],
  );
  const expired = useMemo(() => filterLast7Days(done.filter(isExpired)), [done]);

  const approvalsMap: Record<SectionKey, import('../../types/approval').Approval[]> = {
    toGive,
    toReceive,
    approved,
    rejected,
    expired,
  };

  const toggleSection = (key: SectionKey) => {
    setOpenSection((prev) => (prev === key ? null : key));
  };

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-1 mb-4">
        <h2 className="text-base font-semibold text-ink">Approvals</h2>
        <button
          onClick={() => navigate('/approvals')}
          className="flex items-center gap-1 text-xs text-accent-ink hover:text-accent-ink transition-colors"
        >
          View all
          <ArrowRight size={14} />
        </button>
      </div>

      <div className="flex-1 space-y-1 overflow-y-auto pr-1">
        {SECTIONS.map(({ key, title, emptyText, showActions, headerBg, icon: Icon }) => {
          const items = approvalsMap[key];
          const isOpen = openSection === key;

          return (
            <div key={key} data-testid={`section-${key}`}>
              <button
                type="button"
                onClick={() => toggleSection(key)}
                className={`w-full flex items-center gap-2 px-3 py-2.5 rounded-md
                  ${headerBg} hover:bg-surface-sunken/60 transition-colors duration-150
                  cursor-pointer select-none`}
                aria-expanded={isOpen}
                data-testid={`section-header-${key}`}
              >
                <span
                  className="transition-transform duration-200 inline-flex"
                  style={{ transform: isOpen ? 'rotate(0deg)' : 'rotate(-90deg)' }}
                >
                  <ChevronDown size={16} className="text-ink-muted" />
                </span>
                <Icon size={14} className="text-ink-muted shrink-0" />
                <span className="text-sm font-semibold text-ink">{title}</span>
                <span className="ml-auto inline-flex items-center justify-center min-w-[24px] h-5 px-1.5 rounded-full text-xs font-semibold bg-surface-sunken text-ink">
                  {items.length}
                </span>
              </button>

              {isOpen && (
                <div className="pt-2 pb-1 px-1" data-testid={`section-content-${key}`}>
                  <ApprovalColumn
                    title={title}
                    approvals={items}
                    compact
                    emptyText={emptyText}
                    showActions={showActions}
                    hideTitle
                    maxPageSize={5}
                  />
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
