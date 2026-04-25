import type { Config } from 'tailwindcss'

export default {
  content: ['./app/**/*.{ts,tsx}', './components/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        bg: '#030303',
        panel: '#0b0b0f',
        accent: '#33d3ff'
      }
    }
  },
  plugins: []
} satisfies Config
