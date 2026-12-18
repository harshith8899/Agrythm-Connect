/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        'trust-navy': '#0F2444',
        'trust-green': '#1E6F43',
        'trust-canvas': '#F8FAFC',
        'trust-card': '#FFFFFF',
      },
      keyframes: {
        'orbit-spin': {
          from: { transform: 'rotate(0deg)' },
          to: { transform: 'rotate(360deg)' },
        },
        'orbit-counter': {
          from: { transform: 'rotate(0deg)' },
          to: { transform: 'rotate(-360deg)' },
        },
      },
      animation: {
        'orbit-slow': 'orbit-spin 22s linear infinite',
        'orbit-counter': 'orbit-counter 22s linear infinite',
      },
    },
  },
  plugins: [],
}
