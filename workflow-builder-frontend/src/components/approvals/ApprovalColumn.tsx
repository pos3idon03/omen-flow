import { useEffect, useId, useRef, useState, type RefObject } from 'react';
import type { Approval } from '../../types/approval';
import ApprovalCard from './ApprovalCard';

const CARD_GAP = 8; // space-y-2
const DEFAULT_PAGE_SIZE = 4;
const PAGE_BUTTON =
  'rounded border border-spotify-line/30 px-2 py-1 hover:border-spotify-line disabled:cursor-not-allowed disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green';

interface ApprovalColumnProps {
  title: string;
  approvals: Approval[];
  empty: string;
  canAnswer?: boolean;
  onOpen: (approval: Approval) => void;
  headingRef?: RefObject<HTMLHeadingElement>;
}

export default function ApprovalColumn({
  title, approvals, empty, canAnswer = false, onOpen, headingRef,
}: ApprovalColumnProps) {
  const titleId = useId();
  const cardsRef = useRef<HTMLDivElement>(null);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [wantedPage, setWantedPage] = useState(1);

  // As many cards on a page as fit. A higher card than the first one scrolls.
  useEffect(() => {
    const box = cardsRef.current;
    if (!box) return;
    const fit = () => {
      const card = box.querySelector<HTMLElement>('[data-approval-card]')?.offsetHeight;
      if (!card || !box.clientHeight) return;
      setPageSize(Math.max(1, Math.floor((box.clientHeight + CARD_GAP) / (card + CARD_GAP))));
    };
    const observer = new ResizeObserver(fit);
    observer.observe(box);
    fit();
    return () => observer.disconnect();
  }, [approvals]);

  const pages = Math.max(1, Math.ceil(approvals.length / pageSize));
  const page = Math.min(wantedPage, pages);
  const start = (page - 1) * pageSize;

  return (
    <section
      aria-labelledby={titleId}
      className="flex min-h-0 min-w-[min(340px,100%)] flex-1 flex-col rounded-xl bg-spotify-darkgray/50 p-5"
    >
      <h2
        ref={headingRef}
        tabIndex={headingRef && -1}
        className="mb-3 rounded text-sm font-semibold text-spotify-white focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
      >
        <span id={titleId}>{title}</span>{' '}
        <span className="ml-1 text-xs font-normal text-spotify-lightgray">({approvals.length})</span>
      </h2>
      <div ref={cardsRef} className="min-h-0 flex-1 overflow-y-auto">
        {approvals.length === 0 ? (
          <p className="py-4 text-center text-xs text-spotify-lightgray">{empty}</p>
        ) : (
          <ul className="space-y-2">
            {approvals.slice(start, start + pageSize).map((a) => (
              <ApprovalCard key={a.id} approval={a} canAnswer={canAnswer} onOpen={() => onOpen(a)} />
            ))}
          </ul>
        )}
      </div>
      {pages > 1 && (
        <div className="mt-3 flex shrink-0 items-center justify-between text-xs text-spotify-lightgray">
          <button
            type="button"
            aria-label={`Previous page of ${title}`}
            onClick={() => setWantedPage(page - 1)}
            disabled={page === 1}
            className={PAGE_BUTTON}
          >
            Prev
          </button>
          <span>Page {page} / {pages}</span>
          <button
            type="button"
            aria-label={`Next page of ${title}`}
            onClick={() => setWantedPage(page + 1)}
            disabled={page === pages}
            className={PAGE_BUTTON}
          >
            Next
          </button>
        </div>
      )}
    </section>
  );
}
