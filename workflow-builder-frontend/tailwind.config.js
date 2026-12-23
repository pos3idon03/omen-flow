import look from './src/theme/preset.js';

/** @type {import('tailwindcss').Config} */
export default {
  presets: [look],
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  plugins: [],
};
