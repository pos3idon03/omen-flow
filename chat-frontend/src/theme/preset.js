/** The Tailwind side of theme.css. Both apps build with it. */
const names = [
  'canvas',
  'surface',
  'surface-raised',
  'surface-sunken',
  'line',
  'line-strong',
  'ink',
  'ink-muted',
  'ink-subtle',
  'accent',
  'accent-hover',
  'on-accent',
  'accent-soft',
  'accent-ink',
  'focus',
  'success',
  'success-soft',
  'warning',
  'warning-soft',
  'danger',
  'danger-soft',
  'info',
  'info-soft',
  'danger-fill',
  'danger-hover',
  'on-danger',
  'node-agent',
  'node-router',
  'node-human',
  'node-transformer',
];

export default {
  theme: {
    extend: {
      colors: {
        ...Object.fromEntries(names.map((name) => [name, `rgb(var(--${name}) / <alpha-value>)`])),
        scrim: 'var(--scrim)',
      },
      // sm: menu items. md: buttons and fields. lg: cards, menus, bubbles. xl: dialogs. full: switches, avatars, badges.
      borderRadius: { sm: '6px', DEFAULT: '6px', md: '8px', lg: '12px', xl: '16px' },
      boxShadow: { card: 'var(--shadow-card)', float: 'var(--shadow-float)', modal: 'var(--shadow-modal)' },
      transitionDuration: { DEFAULT: '120ms' },
      transitionTimingFunction: { DEFAULT: 'cubic-bezier(0.2, 0, 0, 1)' },
      fontFamily: {
        sans: ['IBM Plex Sans', 'Helvetica Neue', 'Arial', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
    },
  },
};
