/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: ["class", '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        bg: "var(--vtf-bg)",
        surface: "var(--vtf-surface)",
        "surface-quiet": "var(--vtf-surface-quiet)",
        "surface-elevated": "var(--vtf-surface-elevated)",
        ink: "var(--vtf-ink)",
        muted: "var(--vtf-muted)",
        accent: "var(--vtf-accent)",
        "accent-soft": "var(--vtf-accent-soft)",
        correct: "var(--vtf-correct)",
        "correct-soft": "var(--vtf-correct-soft)",
        wrong: "var(--vtf-wrong)",
        "wrong-soft": "var(--vtf-wrong-soft)",
        hairline: "var(--vtf-hairline)",
        "hairline-subtle": "var(--vtf-hairline-subtle)",
      },
      fontFamily: {
        serif: ['"Instrument Serif"', "Georgia", "serif"],
        sans: ['"Inter Tight"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
      borderRadius: {
        sm: "var(--vtf-radius-sm)",
        md: "var(--vtf-radius-md)",
        lg: "var(--vtf-radius-lg)",
      },
      boxShadow: {
        glass: "var(--vtf-shadow-glass)",
        soft: "var(--vtf-shadow-soft)",
      },
      transitionTimingFunction: {
        spring: "var(--vtf-ease-spring)",
      },
      transitionDuration: {
        fast: "var(--vtf-dur-fast)",
        base: "var(--vtf-dur-base)",
      },
    },
  },
  plugins: [],
};
