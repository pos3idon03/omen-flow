import { useState } from 'react';
import { Check, Circle, CircleDot, X } from 'lucide-react';
import type { PlanStep } from '../../utils/runProgress';

const LOOKS = {
  done: { Icon: Check, icon: 'text-spotify-green', text: 'text-spotify-lightgray', word: 'done' },
  failed: { Icon: X, icon: 'text-spotify-red', text: 'text-spotify-red', word: 'failed' },
  active: { Icon: CircleDot, icon: 'text-spotify-green', text: 'text-spotify-white font-medium', word: 'at work' },
  pending: { Icon: Circle, icon: 'text-spotify-lightgray', text: 'text-spotify-lightgray', word: 'not begun' },
} as const;

interface Row {
  text: string;
  status: PlanStep['status'];
}

/** What is done and what is left as counts, and the steps that are at work by name. */
function inShort(steps: PlanStep[]): Row[] {
  const count = (status: PlanStep['status'], end: string): Row[] => {
    const n = steps.filter((step) => step.status === status).length;
    return n > 0 ? [{ text: `${n} step${n === 1 ? '' : 's'} ${end}`, status }] : [];
  };
  return [
    ...count('done', 'done'),
    ...count('failed', 'failed'),
    ...steps.filter((step) => step.status === 'active').map(({ title, status }) => ({ text: title, status })),
    ...count('pending', 'left'),
  ];
}

export default function PlanProgress({ steps, agent }: { steps: PlanStep[]; agent?: string }) {
  const [isOpen, setIsOpen] = useState(false);
  const rows: Row[] = isOpen ? steps.map(({ title, status }) => ({ text: title, status })) : inShort(steps);
  // Beside the last line where that is short: a panel can be low.
  const isBeside = !isOpen && rows[rows.length - 1].status !== 'active';

  return (
    <div className="mt-2 text-xs">
      {agent && <p className="mb-1.5 font-medium text-spotify-silver break-words">{agent}</p>}
      <ul className="space-y-1.5">
        {rows.map(({ text, status }, i) => {
          const { Icon, icon, text: look, word } = LOOKS[status];
          return (
            <li key={i} className={`flex gap-1.5 ${look}`}>
              <Icon size={14} aria-hidden className={`mt-px shrink-0 ${icon}`} />
              <span className="min-w-0 break-words">
                {text}
                {isOpen && <span className={status === 'failed' ? '' : 'sr-only'}> ({word})</span>}
              </span>
            </li>
          );
        })}
      </ul>
      <button
        type="button"
        aria-expanded={isOpen}
        onClick={() => setIsOpen(!isOpen)}
        className={`mt-1 md:block md:ml-auto ${isBeside ? 'md:-mt-5' : ''} py-1 text-left font-medium text-spotify-green hover:underline rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green`}
      >
        {isOpen ? 'Show fewer steps' : 'Show all steps'}
      </button>
    </div>
  );
}
