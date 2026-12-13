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
          supervisor: '#A855F7',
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
