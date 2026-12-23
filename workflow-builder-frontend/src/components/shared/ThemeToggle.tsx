import { useRef, type KeyboardEvent } from 'react';
import { Monitor, Moon, Sun } from 'lucide-react';
import { useTheme, type ThemeChoice } from '../../theme/theme';

const CHOICES: { value: ThemeChoice; label: string; icon: typeof Sun }[] = [
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
  { value: 'system', label: 'System', icon: Monitor },
];

const STEP: Record<string, number> = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };

/** Light, dark or as the system says. For the settings page. */
export default function ThemeToggle() {
  const { choice, choose } = useTheme();
  const ref = useRef<HTMLDivElement>(null);
  const at = CHOICES.findIndex((c) => c.value === choice);

  const onKeyDown = (e: KeyboardEvent) => {
    if (!STEP[e.key]) return;
    e.preventDefault();
    const next = (at + STEP[e.key] + CHOICES.length) % CHOICES.length;
    choose(CHOICES[next].value);
    ref.current?.querySelectorAll('button')[next].focus();
  };

  return (
    <div
      ref={ref}
      role="radiogroup"
      aria-label="Theme"
      onKeyDown={onKeyDown}
      className="relative inline-grid w-full max-w-xs grid-cols-3 rounded-md bg-surface-sunken p-[3px]"
    >
      <span
        aria-hidden
        className="absolute bottom-[3px] left-[3px] top-[3px] w-[calc((100%-6px)/3)] rounded-sm bg-surface ring-1 ring-line-strong"
        style={{ transform: `translateX(${at * 100}%)`, transition: 'transform var(--dur-slow) var(--ease-out)' }}
      />
      {CHOICES.map(({ value, label, icon: Icon }, i) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={i === at}
          tabIndex={i === at ? 0 : -1}
          onClick={() => choose(value)}
          className={`relative flex min-h-[28px] items-center justify-center gap-1.5 rounded-sm px-3 text-[13px] font-medium transition-colors
            ${i === at ? 'text-ink' : 'text-ink-muted hover:text-ink'}`}
        >
          <Icon size={16} aria-hidden />
          {label}
        </button>
      ))}
    </div>
  );
}

/** One button that turns the light on or off. For the top of a page or the foot of a menu. */
export function ThemeButton({ className = '' }: { className?: string }) {
  const { theme, choose } = useTheme();
  const dark = theme === 'dark';
  const label = dark ? 'Use the light theme' : 'Use the dark theme';
  const Icon = dark ? Sun : Moon;
  return (
    <button
      type="button"
      onClick={() => choose(dark ? 'light' : 'dark')}
      aria-label={label}
      title={label}
      className={`btn btn-ghost h-8 w-8 shrink-0 p-0 ${className}`}
    >
      <Icon size={18} aria-hidden />
    </button>
  );
}
