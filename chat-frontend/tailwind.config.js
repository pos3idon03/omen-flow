/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      screens: {
        // Little height: above the keyboard of a phone. `flat`: a phone on its side.
        low: { raw: '(max-height: 500px)' },
        flat: { raw: '(max-height: 500px) and (min-width: 640px)' },
      },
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
          lavender: '#F0ECFB',
        },
      },
      fontFamily: {
        sans: ['IBM Plex Sans', 'Helvetica Neue', 'Arial', 'sans-serif'],
        display: ['IBM Plex Sans', 'Helvetica Neue', 'Arial', 'sans-serif'],
        text: ['IBM Plex Sans', 'Helvetica Neue', 'Arial', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
