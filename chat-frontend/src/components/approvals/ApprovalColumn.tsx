import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Approval } from '../../types/approval';
import { useApprovalStore } from '../../stores/approvalStore';
import ApprovalCard from './ApprovalCard';
import ApprovalDetailModal from './ApprovalDetailModal';

const CARD_GAP = 8; // space-y-2
const FALLBACK_CARD_HEIGHT = 160;
const DEFAULT_PAGE_SIZE = 4;

function computePageSize(containerHeight: number, cardHeight: number): number {
  if (cardHeight <= 0) return DEFAULT_PAGE_SIZE;
  return Math.max(1, Math.floor((containerHeight + CARD_GAP) / (cardHeight + CARD_GAP)));
}

interface ApprovalColumnProps {
  title: string;
  approvals: Approval[];
  compact?: boolean;
  emptyText?: string;
  showActions?: boolean;
  hideTitle?: boolean;
  /** Fixed page size; bypasses ResizeObserver-based dynamic sizing. */
  maxPageSize?: number;
}

export default function ApprovalColumn({
  title,
  approvals,
  compact = false,
  emptyText = 'No items',
  showActions = false,
  hideTitle = false,
  maxPageSize,
}: ApprovalColumnProps) {
  const useFixedPageSize = maxPageSize !== undefined;
  const [selected, setSelected] = useState<Approval | null>(null);
  // Somebody else can answer or close it while it is open: then it is in another list.
  const latest = useApprovalStore((s) => selected && [...s.toGive, ...s.toReceive, ...s.done].find((a) => a.id === selected.id));
  const [currentPage, setCurrentPage] = useState(1);
  const [pageSize, setPageSize] = useState(maxPageSize ?? DEFAULT_PAGE_SIZE);
  const cardContainerRef = useRef<HTMLDivElement>(null);
  const measuredCardHeight = useRef(FALLBACK_CARD_HEIGHT);

  const recalcPageSize = useCallback(() => {
    const el = cardContainerRef.current;
    if (!el) return;
    const containerH = el.clientHeight;
    if (containerH === 0) return;
    const firstCard = el.querySelector<HTMLElement>('[data-approval-card]');
    if (firstCard && firstCard.offsetHeight > 0) {
      measuredCardHeight.current = firstCard.offsetHeight;
    }
    const fit = computePageSize(containerH, measuredCardHeight.current);
    setPageSize(fit);
  }, []);

  useEffect(() => {
    if (useFixedPageSize) return;
    const el = cardContainerRef.current;
    if (!el) return;
    const observer = new ResizeObserver(() => recalcPageSize());
    observer.observe(el);
    return () => observer.disconnect();
  }, [useFixedPageSize, recalcPageSize]);

  useEffect(() => {
    if (useFixedPageSize || approvals.length === 0) return;
    const frame = requestAnimationFrame(() => recalcPageSize());
    return () => cancelAnimationFrame(frame);
  }, [useFixedPageSize, approvals, recalcPageSize]);

  const totalPages = Math.max(1, Math.ceil(approvals.length / pageSize));

  const clampedPage = Math.min(currentPage, totalPages);
  useEffect(() => {
    if (currentPage > totalPages) setCurrentPage(totalPages);
  }, [currentPage, totalPages]);

  const visibleApprovals = useMemo(() => {
    const start = (clampedPage - 1) * pageSize;
    return approvals.slice(start, start + pageSize);
  }, [approvals, clampedPage, pageSize]);

  useEffect(() => {
    setCurrentPage(1);
  }, [approvals]);

  return (
    <div className="flex flex-col h-full min-h-0">
      {!hideTitle && (
        <h3 className="text-sm font-semibold text-spotify-white mb-3 flex items-center gap-2">
          {title}
          <span className="text-xs font-normal text-spotify-lightgray">
            ({approvals.length})
          </span>
        </h3>
      )}
      <div ref={cardContainerRef} className={`space-y-2 ${useFixedPageSize ? '' : 'flex-1 min-h-0 overflow-hidden'}`}>
        {approvals.length === 0 ? (
          <p className="text-xs text-spotify-lightgray py-4 text-center">{emptyText}</p>
        ) : (
          visibleApprovals.map((a) => (
            <ApprovalCard
              key={a.id}
              approval={a}
              compact={compact}
              showActions={showActions}
              onOpen={showActions ? () => setSelected(a) : undefined}
              onView={!showActions ? () => setSelected(a) : undefined}
            />
          ))
        )}
      </div>
      {approvals.length > pageSize && (
        <div className="mt-3 shrink-0 flex items-center justify-between text-xs text-spotify-lightgray">
          <button
            type="button"
            onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
            disabled={currentPage === 1}
            className="px-2 py-1 rounded border border-spotify-lightgray/30 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            Prev
          </button>
          <span>
            Page {currentPage} / {totalPages}
          </span>
          <button
            type="button"
            onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
            disabled={currentPage === totalPages}
            className="px-2 py-1 rounded border border-spotify-lightgray/30 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            Next
          </button>
        </div>
      )}

      <ApprovalDetailModal
        approval={latest ?? selected}
        open={!!selected}
        onClose={() => setSelected(null)}
        readOnly={!showActions}
      />
    </div>
  );
}
