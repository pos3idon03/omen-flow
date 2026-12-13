import { useState, useRef, useEffect } from 'react';
import { ChevronDown } from 'lucide-react';

interface MultiSelectDropdownProps {
  label: string;
  options: string[];
  selected: string[];
  onChange: (selected: string[]) => void;
}

export default function MultiSelectDropdown({ label, options, selected, onChange }: MultiSelectDropdownProps) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const toggle = (value: string) => {
    if (selected.includes(value)) {
      onChange(selected.filter((s) => s !== value));
    } else {
      onChange([...selected, value]);
    }
  };

  return (
    <div ref={ref} className="relative flex-1 md:flex-none">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex items-center gap-1.5 px-3 py-1.5 text-xs border border-spotify-gray rounded-lg
          bg-white hover:bg-spotify-darkgray text-spotify-silver transition-colors w-full md:min-w-[120px] justify-between
          focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
      >
        <span className="truncate">
          {selected.length === 0
            ? label
            : `${label} (${selected.length})`}
        </span>
        <ChevronDown size={12} className="shrink-0" aria-hidden />
      </button>

      {open && (
        <div className="absolute z-50 mt-1 w-56 bg-white border border-spotify-gray rounded-lg shadow-lg max-h-60 overflow-y-auto">
          {selected.length > 0 && (
            <button
              type="button"
              onClick={() => onChange([])}
              className="w-full px-3 py-2 text-left text-xs font-medium text-spotify-green hover:bg-spotify-darkgray
                focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-spotify-green"
            >
              Clear
            </button>
          )}
          {options.length === 0 && (
            <div className="px-3 py-2 text-xs text-spotify-lightgray">No options</div>
          )}
          {options.map((opt) => (
            <label
              key={opt}
              className="flex min-h-[44px] md:min-h-0 items-center gap-2 px-3 py-2 text-xs text-spotify-white hover:bg-spotify-darkgray cursor-pointer"
            >
              <input
                type="checkbox"
                checked={selected.includes(opt)}
                onChange={() => toggle(opt)}
                className="rounded border-spotify-gray text-spotify-green focus:ring-spotify-green accent-spotify-green"
              />
              <span className="truncate">{opt}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  );
}
