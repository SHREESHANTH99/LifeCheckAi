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
        "bg-primary": "#111215",
        "bg-secondary": "#1e2026",
        "bg-card": "#181a20",
        "bg-card-hover": "#21242c",
        "border-default": "#2a2d36",
        "border-light": "#3b404d",

        "text-primary": "#f4f4f6",
        "text-secondary": "#a1a5b0",
        "text-muted": "#8b909e",

        "accent-primary": "#4FA8C4",

        safe: "#10B981",
        warning: "#F59E0B",
        danger: "#EF4444",
      },
      fontFamily: {
        sans: ['"Inter"', "ui-sans-serif", "system-ui", "-apple-system", "BlinkMacSystemFont", '"Segoe UI"', "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      boxShadow: {
        glow: "0 0 20px rgba(79, 168, 196, 0.14)",
        "glow-sm": "0 0 10px rgba(79, 168, 196, 0.10)",
        "glow-danger": "0 0 20px rgba(239, 68, 68, 0.14)",
        "glow-warning": "0 0 20px rgba(245, 158, 11, 0.14)",
        card: "0 1px 2px rgba(0, 0, 0, 0.28)",
      },
      animation: {
        float: "float 6s ease-in-out infinite",
        "pulse-slow": "pulse 3s ease-in-out infinite",
        "fade-in": "fadeIn 0.35s ease-out",
        "slide-up": "slideUp 0.35s ease-out",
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
          "0%": { transform: "translateY(16px)", opacity: "0" },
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
