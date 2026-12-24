import { Check, Loader2 } from 'lucide-react';
import { openKeys, type SoulProposal } from '../../hooks/useSoulAgent';
import type { SoulFields, SoulKey } from '../../types/settings';
import { SOUL_SECTIONS } from '../../utils/soulSections';
import ChangedText from '../planner/ChangedText';
import { VisibleText } from '../shared/ActionArguments';
import Button from '../shared/Button';
import SaveError from '../shared/SaveError';

interface SoulProposalListProps {
  proposal: SoulProposal;
  /** What stands in the form now. */
  form: SoulFields;
  /** No newer one takes its place. */
  isLatest: boolean;
  leftOut: Record<SoulKey, boolean>;
  onToggle: (key: SoulKey) => void;
  onApprove: (keys: SoulKey[]) => void;
  isSaving: boolean;
  /** The agent is writing, so another proposal may come. */
  isBusy: boolean;
  saveError: string;
}

/** The texts that the Soul Agent proposes. The person approves all or some of them. */
export default function SoulProposalList({
  proposal, form, isLatest, leftOut, onToggle, onApprove, isSaving, isBusy, saveError,
}: SoulProposalListProps) {
  const { texts, basis, saved } = proposal;
  const sections = SOUL_SECTIONS.filter(({ key }) => texts[key] !== undefined);
  const open = openKeys(proposal);
  const chosen = open.filter((key) => !leftOut[key]);
  if (sections.length === 0) return null;

  const savedSection = (key: SoulKey, title: string) => (
    <div key={key} className="rounded-lg border border-line bg-surface p-3">
      <p className="flex items-center gap-2 text-sm font-medium text-ink">
        <Check size={14} aria-hidden className="shrink-0 text-success" /> {title}: saved
      </p>
      <details className="mt-1 text-sm">
        <summary className="cursor-pointer rounded-sm text-xs font-medium text-accent-ink hover:underline">Text before</summary>
        <p className="mt-1 whitespace-pre-wrap break-words text-ink">
          {saved[key] ? <VisibleText text={saved[key]!} /> : <span className="text-ink-muted">Empty</span>}
        </p>
      </details>
    </div>
  );

  if (!isLatest) {
    return (
      <div className="mt-2 space-y-3">
        {sections.filter(({ key }) => !open.includes(key)).map(({ key, title }) => savedSection(key, title))}
        {open.length > 0 && (
          <details className="text-xs text-ink-muted">
            <summary className="cursor-pointer rounded-sm hover:underline">A newer proposal takes the place of this one.</summary>
            {sections.filter(({ key }) => open.includes(key)).map(({ key, title }) => (
              <div key={key} className="mt-2">
                <p className="font-medium text-ink">{title}</p>
                <p className="whitespace-pre-wrap break-words"><VisibleText text={texts[key]!} /></p>
              </div>
            ))}
          </details>
        )}
      </div>
    );
  }
  return (
    <div className="mt-3 space-y-3">
      <ul className="space-y-3">
        {sections.map(({ key, title }) => (
          <li key={key}>
            {saved[key] !== undefined ? savedSection(key, title) : (
              <div className="rounded-lg border border-line bg-surface p-3">
                <label className="flex cursor-pointer items-start gap-2 text-sm font-medium text-ink">
                  <input
                    type="checkbox"
                    checked={!leftOut[key]}
                    onChange={() => onToggle(key)}
                    disabled={isSaving}
                    className="mt-0.5 h-4 w-4 shrink-0 accent-accent"
                  />
                  {title}
                </label>
                {form[key] !== basis[key] && (
                  <p role="status" className="mt-2 text-sm text-warning">
                    You changed this section in the form after this proposal. Approving replaces your text.
                  </p>
                )}
                <ChangedText before={form[key] || null} after={texts[key] || null} emptied="This section becomes empty." isMono={false} />
              </div>
            )}
          </li>
        ))}
      </ul>
      <SaveError text={saveError} />
      {open.length > 0 && (
        <div className="flex justify-end">
          <Button
            size="sm"
            type="button"
            disabled={chosen.length === 0 || isBusy}
            aria-disabled={isSaving}
            onClick={() => !isSaving && onApprove(chosen)}
          >
            {isSaving ? <Loader2 size={14} aria-hidden className="animate-spin motion-reduce:animate-none" /> : <Check size={14} aria-hidden />}
            {isSaving ? 'Saving...' : `Approve and save (${chosen.length})`}
          </Button>
        </div>
      )}
    </div>
  );
}
