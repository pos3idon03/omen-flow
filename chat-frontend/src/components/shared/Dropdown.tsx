import {
  useState,
  useRef,
  useEffect,
  useCallback,
  useMemo,
  type ReactNode,
  type KeyboardEvent,
} from 'react';
import { ChevronDown, Search, Check, Loader2 } from 'lucide-react';
import Pop from './Pop';

export interface DropdownOption {
  value: string;
  label: string;
  sublabel?: string;
  icon?: ReactNode;
}

export interface DropdownProps {
  value: string | null;
  onChange: (value: string) => void;
  options: DropdownOption[];
  placeholder?: string;
  icon?: ReactNode;
  label?: string;
  searchable?: boolean;
  searchPlaceholder?: string;
  loading?: boolean;
  disabled?: boolean;
  emptyMessage?: string;
  className?: string;
}

const SEARCH_THRESHOLD = 5;

export default function Dropdown({
  value,
  onChange,
  options,
  placeholder = 'Select...',
  icon,
  label,
  searchable,
  searchPlaceholder = 'Search...',
  loading = false,
  disabled = false,
  emptyMessage = 'No options available',
  className = '',
}: DropdownProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [highlightIndex, setHighlightIndex] = useState(-1);

  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const showSearch =
    searchable !== undefined ? searchable : options.length > SEARCH_THRESHOLD;

  const filtered = useMemo(() => {
    if (!query.trim()) return options;
    const q = query.toLowerCase();
    return options.filter(
      (o) =>
        o.label.toLowerCase().includes(q) ||
        (o.sublabel && o.sublabel.toLowerCase().includes(q)),
    );
  }, [options, query]);

  const selectedOption = useMemo(
    () => options.find((o) => o.value === value) ?? null,
    [options, value],
  );

  useEffect(() => {
    if (!open) {
      setQuery('');
      setHighlightIndex(-1);
      return;
    }
    requestAnimationFrame(() => {
      if (showSearch && searchRef.current) {
        searchRef.current.focus();
      }
    });
  }, [open, showSearch]);

  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [open]);

  useEffect(() => {
    setHighlightIndex(-1);
  }, [query]);

  const scrollHighlightIntoView = useCallback((index: number) => {
    if (!listRef.current) return;
    const items = listRef.current.querySelectorAll('[data-dropdown-option]');
    items[index]?.scrollIntoView({ block: 'nearest' });
  }, []);

  const select = useCallback(
    (val: string) => {
      onChange(val);
      setOpen(false);
      triggerRef.current?.focus();
    },
    [onChange],
  );

  const handleTriggerKeyDown = useCallback(
    (e: KeyboardEvent) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        setOpen(true);
      }
    },
    [],
  );

  const handlePanelKeyDown = useCallback(
    (e: KeyboardEvent) => {
      switch (e.key) {
        case 'ArrowDown': {
          e.preventDefault();
          const next = highlightIndex < filtered.length - 1 ? highlightIndex + 1 : 0;
          setHighlightIndex(next);
          scrollHighlightIntoView(next);
          break;
        }
        case 'ArrowUp': {
          e.preventDefault();
          const prev = highlightIndex > 0 ? highlightIndex - 1 : filtered.length - 1;
          setHighlightIndex(prev);
          scrollHighlightIntoView(prev);
          break;
        }
        case 'Enter': {
          e.preventDefault();
          if (highlightIndex >= 0 && highlightIndex < filtered.length) {
            select(filtered[highlightIndex].value);
          }
          break;
        }
        case 'Escape': {
          e.preventDefault();
          setOpen(false);
          triggerRef.current?.focus();
          break;
        }
        case 'Tab': {
          setOpen(false);
          break;
        }
      }
    },
    [highlightIndex, filtered, select, scrollHighlightIntoView],
  );

  return (
    <div ref={containerRef} className={`relative ${className}`}>
      {label && (
        <span className="block text-xs font-medium text-ink-muted mb-1">
          {label}
        </span>
      )}

      <button
        ref={triggerRef}
        type="button"
        disabled={disabled}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={handleTriggerKeyDown}
        aria-haspopup="listbox"
        aria-expanded={open}
        className={`w-full flex items-center gap-2 px-3 py-2 rounded-md
          bg-surface border text-sm text-left
          transition-colors outline-none
          ${open ? 'border-focus ring-1 ring-focus' : 'border-line-strong'}
          ${disabled ? 'bg-surface-sunken text-ink-subtle cursor-not-allowed' : 'cursor-pointer hover:border-ink-muted'}
          focus:border-focus focus:ring-1 focus:ring-focus`}
      >
        {icon && (
          <span className="shrink-0 text-ink-subtle">{icon}</span>
        )}

        <span
          className={`flex-1 truncate ${selectedOption ? 'text-ink' : 'text-ink-subtle'}`}
        >
          {selectedOption?.label ?? placeholder}
        </span>

        {loading ? (
          <Loader2 size={14} className="shrink-0 text-ink-subtle animate-spin" />
        ) : (
          <ChevronDown
            size={14}
            className={`shrink-0 text-ink-muted transition-transform duration-200 ${open ? 'rotate-180' : ''}`}
          />
        )}
      </button>

      {open && (
        <Pop
          role="listbox"
          onKeyDown={handlePanelKeyDown}
          className="menu absolute left-0 right-0 mt-1 origin-top overflow-hidden"
        >
          {showSearch && (
            <div className="mb-1 flex items-center gap-2 border-b border-line px-2.5 py-2 focus-within:border-focus">
              <Search size={14} className="shrink-0 text-ink-subtle" />
              <input
                ref={searchRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={handlePanelKeyDown}
                placeholder={searchPlaceholder}
                className="flex-1 bg-transparent text-sm text-ink placeholder-ink-subtle outline-none"
              />
            </div>
          )}

          <div ref={listRef} className="max-h-[240px] overflow-y-auto">
            {loading && filtered.length === 0 ? (
              <div className="flex items-center justify-center py-6">
                <Loader2 size={20} className="text-accent-ink animate-spin" />
              </div>
            ) : filtered.length === 0 ? (
              <div className="px-3 py-4 text-center text-sm text-ink-subtle">
                {emptyMessage}
              </div>
            ) : (
              filtered.map((opt, i) => {
                const isSelected = opt.value === value;
                const isHighlighted = i === highlightIndex;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    data-dropdown-option
                    role="option"
                    aria-selected={isSelected}
                    onClick={() => select(opt.value)}
                    onMouseEnter={() => setHighlightIndex(i)}
                    className={`menu-item ${isSelected ? 'bg-accent-soft hover:bg-accent-soft' : isHighlighted ? 'bg-surface-sunken' : ''}`}
                  >
                    {opt.icon && (
                      <span className="shrink-0 text-ink-subtle">{opt.icon}</span>
                    )}
                    <span className="flex-1 truncate">
                      <span className="text-ink">{opt.label}</span>
                      {opt.sublabel && (
                        <span className="ml-1.5 text-xs text-ink-subtle">
                          {opt.sublabel}
                        </span>
                      )}
                    </span>
                    {isSelected && (
                      <Check size={14} className="shrink-0 text-accent-ink" />
                    )}
                  </button>
                );
              })
            )}
          </div>
        </Pop>
      )}
    </div>
  );
}
