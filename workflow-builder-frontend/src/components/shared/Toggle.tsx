import { useId } from 'react';

export default function Toggle({
  checked,
  onChange,
  label,
  description,
  disabled,
  isCompact,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  description?: string;
  disabled?: boolean;
  /** For a bar: the description is a tooltip, and still read by a screen reader. */
  isCompact?: boolean;
}) {
  const id = useId();
  return (
    <label
      title={isCompact ? description : undefined}
      className={`relative flex items-center justify-between group ${isCompact ? 'shrink-0 gap-2 whitespace-nowrap' : 'gap-3'} ${disabled ? 'cursor-not-allowed' : 'cursor-pointer'}`}
    >
      <div className="flex-1 min-w-0">
        <span id={`${id}-label`} className="text-sm text-ink font-medium">{label}</span>
        {description && (
          <p id={`${id}-help`} className={isCompact ? 'sr-only' : 'text-xs text-ink-muted mt-0.5'}>{description}</p>
        )}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-labelledby={`${id}-label`}
        aria-describedby={description ? `${id}-help` : undefined}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={`relative inline-flex h-5 w-9 shrink-0 rounded-full transition-colors duration-200
          disabled:opacity-50 disabled:cursor-not-allowed
          ${checked ? 'bg-accent' : 'bg-line-strong'}`}
      >
        <span
          className={`pointer-events-none inline-block h-4 w-4 rounded-full bg-surface shadow
            transform transition-transform duration-200 mt-0.5
            ${checked ? 'translate-x-4 ml-0.5' : 'translate-x-0.5'}`}
        />
      </button>
    </label>
  );
}
