import Select from '../shared/Select';
import type { NodeResponse } from '../../types/node';

export interface NextSteps {
  /** The steps that can be chosen. */
  steps: NodeResponse[];
  /** The ids of those this Decision has an arrow to; without it the Decision is not on the canvas yet. */
  connectedIds?: string[];
}

interface StepSelectProps extends NextSteps {
  label?: string;
  'aria-label'?: string;
  value?: string;
  onChange: (id: string | undefined) => void;
  /** What is shown while no step is chosen. */
  empty: string;
}

/** Choose a step by its name. The connected ones come first; for another one it says what is missing. */
export default function StepSelect({ steps, connectedIds, value = '', onChange, empty, ...label }: StepSelectProps) {
  const isConnected = (id: string) => !connectedIds || connectedIds.includes(id);
  const chosen = steps.find((s) => s.id === value);
  const sorted = [...steps.filter((s) => isConnected(s.id)), ...steps.filter((s) => !isConnected(s.id))];

  return (
    <div className="min-w-0">
      <Select
        {...label}
        value={value}
        onChange={(e) => onChange(e.target.value || undefined)}
        options={[
          { value: '', label: empty },
          ...sorted.map((s) => ({ value: s.id, label: isConnected(s.id) ? s.name : `${s.name} (not connected yet)` })),
          ...(value && !chosen ? [{ value, label: 'A step that was deleted' }] : []),
        ]}
      />
      {chosen && !isConnected(chosen.id) && (
        <p role="status" className="mt-1 text-xs text-amber-400">
          Not connected yet: draw an arrow to {chosen.name} on the canvas.
        </p>
      )}
    </div>
  );
}
