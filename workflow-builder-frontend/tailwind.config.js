/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        spotify: {
          black: '#FFFFFF',
          darkgray: '#F5F5F7',
          gray: '#E5E7EB',
          lightgray: '#5B6472',
          line: '#9CA3AF',
          silver: '#4B5563',
          white: '#111827',
          dark: '#111827',
          green: '#7C3AED',
          'green-light': '#8B5CF6',
          red: '#E22134',
          yellow: '#F59B23',
          'node-bg': '#E2E4E9',
        },
        node: {
          agent: '#1DB954',
          router: '#3B82F6',
          human: '#F97316',
          transformer: '#14B8A6',
        },
        eval: {
          zone: '#F8FAFC',
          ground: '#F1F5F9',
          'error-bg': '#FEF2F2',
          'error-text': '#DC2626',
          'success-bg': '#F0FDF4',
          'success-text': '#16A34A',
          warn: '#F97316',
          'graph-tint': '#F0F9FF',
          'vector-tint': '#FFF7ED',
        },
      },
      // Text on the light pages: the bright colours of the palette are for lines and fills, and are too faint as text.
      // Only `text-*` reads this; backgrounds and borders keep their colours.
      textColor: {
        'spotify-red': '#B91C2E',
        'spotify-yellow': '#855000',
        'spotify-green-light': '#6D28D9',
        'amber-300': '#6B4000',
        'amber-400': '#855000',
        'amber-500': '#855000',
        'amber-600': '#855000',
        'yellow-400': '#855000',
        'orange-400': '#A03C00',
        'red-200': '#991B1B',
        'red-300': '#991B1B',
        'red-400': '#B91C2E',
        'red-500': '#B91C2E',
        'green-400': '#166534',
        'green-500': '#166534',
        'green-600': '#166534',
      },
      fontFamily: {
        sans: ['IBM Plex Sans', 'Helvetica Neue', 'Arial', 'sans-serif'],
        display: ['IBM Plex Sans', 'Helvetica Neue', 'Arial', 'sans-serif'],
        text: ['IBM Plex Sans', 'Helvetica Neue', 'Arial', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
    },
  },
  plugins: [],
};
