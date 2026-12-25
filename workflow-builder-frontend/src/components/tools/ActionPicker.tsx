import { memo, useDeferredValue, useId, useMemo, useState } from 'react';
import type { OfferedAction } from '../../api/connectedApps';
import Input from '../shared/Input';
import ActionKind from './ActionKind';

interface ActionPickerProps {
  actions: OfferedAction[];
  chosen: ReadonlySet<string>;
  most: number;
  /** Has to stay the same function: a big app has hundreds of rows. */
  onToggle: (slug: string) => void;
}

/** The actions of an app with a search. An app can have 600 of them. */
export default function ActionPicker({ actions, chosen, most, onToggle }: ActionPickerProps) {
  const id = useId();
  const [text, setText] = useState('');
  // What was chosen when the search last changed: a row does not move away under the mouse.
  const [onTop, setOnTop] = useState(chosen);
  const query = useDeferredValue(text.trim().toLowerCase());

  const searched = useMemo(
    () => actions.map((action) => ({ action, words: `${action.label} ${action.slug} ${action.description}`.toLowerCase() })),
    [actions],
  );
  const shown = useMemo(() => {
    const asked = query.split(/\s+/);
    const found = searched.filter(({ words }) => asked.every((word) => words.includes(word))).map(({ action }) => action);
    return [...found.filter((a) => onTop.has(a.slug)), ...found.filter((a) => !onTop.has(a.slug))];
  }, [searched, query, onTop]);

  if (!actions.length) return <p className="text-sm text-ink-muted">This app has no actions that agents can use.</p>;

  return (
    <div className="space-y-3">
      <Input
        id={id} type="search" label="Search the actions" autoComplete="off" value={text}
        onChange={(e) => {
          setText(e.target.value);
          setOnTop(chosen);
        }}
      />
      <div className="flex flex-wrap justify-between gap-x-4 gap-y-1">
        <p role="status" className="min-w-0 break-words text-xs text-ink-muted">
          {shown.length
            ? `${shown.length} of ${actions.length} actions are shown. Chosen ones come first.`
            : `No action found for "${query}".`}
        </p>
        <p role="status" className="text-xs font-medium text-ink">{chosen.size} of {most} chosen</p>
      </div>
      {shown.length > 0 && (
        <ul aria-label="Actions" className="max-h-[40vh] divide-y divide-line overflow-y-auto rounded-md border border-line">
          {shown.map((action) => (
            <ActionRow key={action.slug} action={action} checked={chosen.has(action.slug)} onToggle={onToggle} />
          ))}
        </ul>
      )}
    </div>
  );
}

const ActionRow = memo(function ActionRow({ action, checked, onToggle }: {
  action: OfferedAction; checked: boolean; onToggle: (slug: string) => void;
}) {
  const id = useId();
  return (
    <li className="px-3 py-2 [contain-intrinsic-size:auto_80px] [content-visibility:auto]">
      <label className="flex min-h-[32px] cursor-pointer items-center gap-3">
        <input
          type="checkbox" className="accent-accent" checked={checked} onChange={() => onToggle(action.slug)}
          aria-describedby={action.description ? id : undefined}
        />
        <span className="min-w-0 flex-1 break-words text-sm text-ink">{action.label}</span>
        <ActionKind kind={action.kind} />
      </label>
      {/* All of it once it is chosen: that is what an agent may do then. */}
      {action.description && (
        <p id={id} className={`break-words pl-[25px] text-xs text-ink-muted ${checked ? '' : 'line-clamp-2'}`}>{action.description}</p>
      )}
    </li>
  );
});
