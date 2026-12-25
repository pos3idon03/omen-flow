import { useId } from 'react';
import TextArea from '../shared/TextArea';

const MOST_RIGHTS = 60;
const LONGEST_RIGHT = 300;

/** A right has no spaces or commas, so a list that was pasted in one line works too. */
export const parseRights = (text: string) => [...new Set(text.split(/[\s,]+/).filter(Boolean))];

/** Why the rights that were typed cannot be saved, or ''. */
export function rightsProblem(text: string | null) {
  if (text === null) return '';
  const rights = parseRights(text);
  if (rights.length > MOST_RIGHTS) return `Keep at most ${MOST_RIGHTS} rights. There are ${rights.length}.`;
  if (rights.some((right) => right.length > LONGEST_RIGHT)) return `A right can have at most ${LONGEST_RIGHT} characters.`;
  return '';
}

interface RightsFieldProps {
  /** What is asked for now. It is not judged: an app can have more rights than an admin may enter. */
  saved: string[];
  /** What was typed, or null while it is the same as what is saved. */
  typed: string | null;
  onChange: (typed: string | null) => void;
}

/** What people allow when they connect an account, one right per line. */
export default function RightsField({ saved, typed, onChange }: RightsFieldProps) {
  const id = useId();
  const before = saved.join('\n');
  const problem = rightsProblem(typed);
  return (
    <div className="space-y-1.5">
      <TextArea
        id={id}
        label="Rights that people are asked for, one per line"
        rows={5}
        spellCheck={false}
        className="font-mono"
        value={typed ?? before}
        onChange={(e) => onChange(e.target.value === before ? null : e.target.value)}
        aria-invalid={Boolean(problem)}
        aria-describedby={`${id}-hint`}
      />
      <p id={`${id}-hint`} className="text-xs text-ink-muted">
        The provider can block a sign-in that asks for other rights than Composio&apos;s default. A change counts for new
        connections only. An empty list works only for an app that needs no rights.
      </p>
      <p role="status" className="text-sm text-danger">{problem}</p>
    </div>
  );
}
