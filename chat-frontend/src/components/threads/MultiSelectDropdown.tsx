import { useState, useRef, useEffect } from 'react';
import { ChevronDown } from 'lucide-react';
import Pop from '../shared/Pop';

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
        className="btn btn-secondary btn-sm w-full md:min-w-[120px] justify-between"
      >
        <span className="truncate">
          {selected.length === 0
            ? label
            : `${label} (${selected.length})`}
        </span>
        <ChevronDown size={12} className="shrink-0" aria-hidden />
      </button>

      {open && (
        <Pop className="menu absolute mt-1 max-h-60 w-56 origin-top overflow-y-auto">
          {selected.length > 0 && (
            <button
              type="button"
              onClick={() => onChange([])}
              className="menu-item font-medium text-accent-ink"
            >
              Clear
            </button>
          )}
          {options.length === 0 && (
            <div className="px-3 py-2 text-xs text-ink-subtle">No options</div>
          )}
          {options.map((opt) => (
            <label
              key={opt}
              className="menu-item min-h-[44px] cursor-pointer md:min-h-0"
            >
              <input
                type="checkbox"
                checked={selected.includes(opt)}
                onChange={() => toggle(opt)}
                className="accent-accent"
              />
              <span className="truncate">{opt}</span>
            </label>
          ))}
        </Pop>
      )}
    </div>
  );
}
