import look from './src/theme/preset.js';

/** @type {import('tailwindcss').Config} */
export default {
  presets: [look],
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      screens: {
        // Little height: above the keyboard of a phone. `flat`: a phone on its side.
        low: { raw: '(max-height: 500px)' },
        flat: { raw: '(max-height: 500px) and (min-width: 640px)' },
      },
    },
  },
  plugins: [],
};
