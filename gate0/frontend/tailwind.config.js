/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        'trust-navy': 'rgb(var(--ac-ink-rgb) / <alpha-value>)',
        'trust-green': 'rgb(var(--ac-accent-rgb) / <alpha-value>)',
        'trust-canvas': 'rgb(var(--ac-canvas-rgb) / <alpha-value>)',
        'trust-card': 'rgb(var(--ac-card-rgb) / <alpha-value>)',
      },
    },
  },
  plugins: [],
}

