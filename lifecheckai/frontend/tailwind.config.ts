import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      borderRadius: {
        card: "0.875rem",
        button: "0.625rem",
      },
      colors: {
        "bg-primary": "rgb(var(--rgb-bg-primary) / <alpha-value>)",
        "bg-secondary": "rgb(var(--rgb-bg-secondary) / <alpha-value>)",
        "bg-card": "rgb(var(--rgb-bg-card) / <alpha-value>)",
        "bg-card-hover": "rgb(var(--rgb-bg-card-hover) / <alpha-value>)",
        "border-default": "rgb(var(--rgb-border-default) / <alpha-value>)",
        "border-light": "rgb(var(--rgb-border-light) / <alpha-value>)",

        "text-primary": "rgb(var(--rgb-text-primary) / <alpha-value>)",
        "text-secondary": "rgb(var(--rgb-text-secondary) / <alpha-value>)",
        "text-muted": "rgb(var(--rgb-text-muted) / <alpha-value>)",

        "accent-primary": "rgb(var(--rgb-accent-primary) / <alpha-value>)",
        "accent-ink": "rgb(var(--rgb-accent-ink) / <alpha-value>)",

        safe: "rgb(var(--rgb-safe) / <alpha-value>)",
        warning: "rgb(var(--rgb-warning) / <alpha-value>)",
        danger: "rgb(var(--rgb-danger) / <alpha-value>)",
      },
      fontFamily: {
        sans: ['"Inter"', "ui-sans-serif", "system-ui", "-apple-system", "BlinkMacSystemFont", '"Segoe UI"', "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      boxShadow: {
        glow: "0 0 20px rgba(72, 169, 197, 0.14)",
        "glow-sm": "0 0 10px rgba(72, 169, 197, 0.10)",
        "glow-danger": "0 0 20px rgba(239, 68, 68, 0.14)",
        "glow-warning": "0 0 20px rgba(245, 158, 11, 0.14)",
        card: "var(--shadow-card)",
        popover: "var(--shadow-popover)",
      },
      animation: {
        float: "float 6s ease-in-out infinite",
        "pulse-slow": "pulse 3s ease-in-out infinite",
        "fade-in": "fadeIn 0.3s ease-out",
        "slide-up": "slideUp 0.3s ease-out",
        "bounce-dot": "bounceDot 1.4s infinite ease-in-out both",
        "orb-pulse": "orbPulse 4s ease-in-out infinite",
        marquee: "marquee 25s linear infinite",
      },
      keyframes: {
        float: {
          "0%, 100%": { transform: "translateY(0)" },
          "50%": { transform: "translateY(-10px)" },
        },
        fadeIn: {
          "0%": { opacity: "0" },
          "100%": { opacity: "1" },
        },
        slideUp: {
          "0%": { transform: "translateY(14px)", opacity: "0" },
          "100%": { transform: "translateY(0)", opacity: "1" },
        },
        bounceDot: {
          "0%, 80%, 100%": { transform: "scale(0)" },
          "40%": { transform: "scale(1)" },
        },
        orbPulse: {
          "0%, 100%": { opacity: "0.8", transform: "scale(1)" },
          "50%": { opacity: "1", transform: "scale(1.05)" },
        },
        marquee: {
          "0%": { transform: "translateX(0)" },
          "100%": { transform: "translateX(-50%)" },
        },
      },
      backgroundImage: {
        "gradient-radial": "radial-gradient(var(--tw-gradient-stops))",
      },
    },
  },
  plugins: [],
};

export default config;
