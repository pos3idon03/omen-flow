/** Stands in a conversation list that could not be loaded, so that it is not taken for an empty one. */
export default function ListFailed({ what, onRetry }: { what: string; onRetry: () => void }) {
  return (
    <div role="status" className="px-3 py-4 text-center">
      <p className="text-xs text-ink-muted">The {what} could not be loaded.</p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-2 rounded-md px-3 py-1.5 text-xs font-medium text-accent-ink hover:bg-surface-sunken
          focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
      >
        Try again
      </button>
    </div>
  );
}
