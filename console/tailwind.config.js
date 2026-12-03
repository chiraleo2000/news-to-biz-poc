/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Segoe UI Variable"', '"Segoe UI"', '"Noto Sans Thai"', "system-ui", "sans-serif"],
        mono: ['"Cascadia Code"', '"JetBrains Mono"', "ui-monospace", "monospace"],
      },
      colors: {
        // Microsoft Foundry (Fluent) neutral + brand palette. Remapping slate/blue means
        // every page picks up the Foundry look even where utility names are unchanged.
        canvas: "#F5F6F8",
        rail: "#FAFBFD",
        line: "#E1E4E8",
        fluent: {
          DEFAULT: "#0F6CBD",
          hover: "#115EA3",
          soft: "#EBF3FC",
          border: "#B4D6FA",
        },
        onprem: { DEFAULT: "#107C41", soft: "#E6F4EA", border: "#A7D7B9" },
        hybrid: { DEFAULT: "#6B21A8", soft: "#F3EFFE", border: "#DDD6FE" },
        slate: {
          50: "#F5F6F8",
          100: "#F0F2F5",
          200: "#E1E4E8",
          300: "#CBD0D6",
        },
        blue: {
          50: "#EBF3FC",
          100: "#DCEAFA",
          200: "#B4D6FA",
          300: "#8FBFF2",
          500: "#2886DE",
          600: "#0F6CBD",
          700: "#115EA3",
          800: "#0E4F8B",
          900: "#0C3B66",
        },
      },
      borderRadius: {
        xl: "0.5rem",
        "2xl": "0.625rem",
      },
      boxShadow: {
        sm: "0 1px 2px rgba(15, 23, 42, 0.04)",
        card: "0 1px 2px rgba(15, 23, 42, 0.04)",
        drawer: "-8px 0 24px rgba(15, 23, 42, 0.12)",
      },
    },
  },
  plugins: [],
};
