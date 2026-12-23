import { useId, useState } from 'react';
import { AlertTriangle } from 'lucide-react';
import Input from '../shared/Input';
import Select from '../shared/Select';
import { expiryProblem, fromMinutes, toMinutes, type ExpiryUnit } from '../../utils/approvalExpiry';

const UNIT_OPTIONS = ['minutes', 'hours', 'days'].map((unit) => ({ value: unit, label: unit }));

interface ApprovalExpiryFieldProps {
  /** Minutes, or what was typed instead of a number. */
  value: unknown;
  onChange: (value: number | string | undefined) => void;
  /** Said while there is a period, for example that the run goes on without an answer. */
  warning: string;
}

/** How long a request waits for its reviewer. */
export default function ApprovalExpiryField({ value, onChange, warning }: ApprovalExpiryFieldProps) {
  const id = useId();
  // Kept as typed: 120 minutes must not turn into 2 hours under the cursor.
  const [{ text, unit }, setTyped] = useState(() => fromMinutes(value));
  const problem = expiryProblem(value);
  const showsWarning = !!warning && !problem && !!text.trim();

  const change = (next: { text: string; unit: ExpiryUnit }) => {
    setTyped(next);
    onChange(toMinutes(next.text, next.unit));
  };

  return (
    <div className="space-y-1.5">
      <div className="flex gap-2">
        <div className="min-w-0 flex-1">
          <Input
            id={`${id}-amount`}
            label="Expires after"
            inputMode="decimal"
            autoComplete="off"
            placeholder="Never"
            value={text}
            onChange={(e) => change({ text: e.target.value, unit })}
            aria-invalid={!!problem}
            aria-describedby={`${problem ? `${id}-problem ` : ''}${showsWarning ? `${id}-warning ` : ''}${id}-help`}
          />
        </div>
        <div className="w-36">
          <Select
            id={`${id}-unit`}
            label="Unit"
            value={unit}
            onChange={(e) => change({ text, unit: e.target.value as ExpiryUnit })}
            options={UNIT_OPTIONS}
          />
        </div>
      </div>
      {problem && <p id={`${id}-problem`} className="text-xs text-warning">{problem}</p>}
      {showsWarning && (
        <p id={`${id}-warning`} className="flex items-start gap-1.5 text-xs text-ink">
          <AlertTriangle size={14} className="shrink-0 text-warning" aria-hidden />
          <span>{warning}</span>
        </p>
      )}
      <p id={`${id}-help`} className="text-xs text-ink-muted">
        Leave it empty and the request never expires. Without an answer in time it is shown as Expired and counts as
        rejected. After 3 in a row in one run, the next request waits without a limit.
      </p>
    </div>
  );
}
