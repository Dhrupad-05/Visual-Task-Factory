/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: ["class", '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        bg: "var(--vtf-bg)",
        surface: "var(--vtf-surface)",
        "surface-elevated": "var(--vtf-surface-elevated)",
        ink: "var(--vtf-ink)",
        muted: "var(--vtf-muted)",
        accent: "var(--vtf-accent)",
        correct: "var(--vtf-correct)",
        wrong: "var(--vtf-wrong)",
        hairline: "var(--vtf-hairline)",
      },
      fontFamily: {
        serif: ['"Instrument Serif"', "Georgia", "serif"],
        sans: ['"Inter Tight"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
      borderRadius: {
        sm: "14px",
        md: "20px",
        lg: "28px",
      },
    },
  },
  plugins: [],
};
