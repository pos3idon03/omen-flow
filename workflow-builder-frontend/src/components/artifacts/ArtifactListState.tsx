import type { ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import { useTemplateStore } from '../../stores/templateStore';
import Button from '../shared/Button';

/** What stands in the place of the list while there is none, or above it when it could not be loaded again. */
export default function ArtifactListState({ empty }: { empty: ReactNode }) {
  const { templates, loading, error, fetchTemplates } = useTemplateStore();
  if (error) {
    return (
      <div className="flex flex-wrap items-center gap-3">
        <p role="alert" className="min-w-0 break-words text-sm text-danger">The artifacts could not be loaded: {error}</p>
        <Button type="button" size="sm" variant="secondary" onClick={() => void fetchTemplates()}>Try again</Button>
      </div>
    );
  }
  if (templates.length > 0) return null;
  if (loading) {
    return (
      <p role="status" className="flex items-center gap-2 py-4 text-sm text-ink-muted">
        <Loader2 size={16} aria-hidden className="animate-spin text-accent-ink motion-reduce:animate-none" /> Loading the artifacts...
      </p>
    );
  }
  return <p className="py-4 text-sm text-ink-muted">{empty}</p>;
}
