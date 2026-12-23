import { create } from 'zustand';

export type ThemeChoice = 'light' | 'dark' | 'system';
export type Theme = 'light' | 'dark';

/** Also read by public/theme.js, which sets the theme before the page is drawn. */
const KEY = 'omen-theme';
const FADE_MS = 240;

const systemDark = () => (typeof window.matchMedia === 'function' ? window.matchMedia('(prefers-color-scheme: dark)') : null);

function stored(): ThemeChoice {
  try {
    const value = localStorage.getItem(KEY);
    return value === 'light' || value === 'dark' ? value : 'system';
  } catch {
    return 'system';
  }
}

const themeOf = (choice: ThemeChoice): Theme => {
  if (choice !== 'system') return choice;
  return systemDark()?.matches ? 'dark' : 'light';
};

let fade = 0;
function show(theme: Theme) {
  const root = document.documentElement;
  if (root.dataset.theme === theme) return;
  root.classList.add('theming');
  root.dataset.theme = theme;
  window.clearTimeout(fade);
  fade = window.setTimeout(() => root.classList.remove('theming'), FADE_MS);
}

interface ThemeStore {
  /** What the person chose. */
  choice: ThemeChoice;
  /** What is shown. */
  theme: Theme;
  choose: (choice: ThemeChoice) => void;
}

export const useTheme = create<ThemeStore>((set) => ({
  choice: stored(),
  theme: themeOf(stored()),
  choose: (choice) => {
    try {
      localStorage.setItem(KEY, choice);
    } catch {
      // No storage: the choice holds until the page is closed.
    }
    const theme = themeOf(choice);
    show(theme);
    set({ choice, theme });
  },
}));

/** Follows the system and other tabs. Call it once, when the app starts. */
export function startTheme() {
  const follow = () => {
    const choice = stored();
    const theme = themeOf(choice);
    show(theme);
    useTheme.setState({ choice, theme });
  };
  follow();
  systemDark()?.addEventListener?.('change', follow);
  window.addEventListener('storage', (e) => {
    if (e.key === KEY || e.key === null) follow();
  });
}

/** A colour of the theme for a place that cannot read CSS, such as a canvas. Read it again when `theme` changes. */
export function themeColor(name: string, alpha = 1): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim() || '128 128 128';
  return `rgba(${value.split(/\s+/).join(', ')}, ${alpha})`;
}
