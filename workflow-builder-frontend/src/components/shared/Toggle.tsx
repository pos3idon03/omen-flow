import { useId } from 'react';

export default function Toggle({
  checked,
  onChange,
  label,
  description,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  description?: string;
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <label className={`flex items-center justify-between gap-3 group ${disabled ? 'cursor-not-allowed' : 'cursor-pointer'}`}>
      <div className="flex-1 min-w-0">
        <span id={`${id}-label`} className="text-sm text-spotify-white font-medium">{label}</span>
        {description && (
          <p id={`${id}-help`} className="text-xs text-spotify-silver mt-0.5">{description}</p>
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
          ${checked ? 'bg-spotify-green' : 'bg-spotify-gray'}`}
      >
        <span
          className={`pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow
            transform transition-transform duration-200 mt-0.5
            ${checked ? 'translate-x-4 ml-0.5' : 'translate-x-0.5'}`}
        />
      </button>
    </label>
  );
}
