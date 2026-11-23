// Every value points at a CSS variable defined in ui/theme.py (css_variables), so the design tokens have one source.
// `theme` (not `extend`) replaces Tailwind's defaults on purpose: only the token scale is available.
// Classes are prefixed `tw-` and Preflight is off so nothing here can restyle Streamlit's own widgets.
const steps = [1, 2, 3, 4, 5, 6, 7, 8];
const spacing = Object.fromEntries([["0", "0px"], ["px", "1px"], ["0.5", "2px"], ...steps.map((i) => [String(i), `var(--space-${i})`])]);

module.exports = {
  prefix: "tw-",
  content: ["./ui/components.py"],
  corePlugins: { preflight: false },
  theme: {
    spacing,
    colors: {
      transparent: "transparent",
      current: "currentColor",
      white: "#ffffff",
      background: "var(--color-background)",
      surface: "var(--color-surface)",
      ink: "var(--color-ink)",
      muted: "var(--color-muted)",
      primary: "var(--color-primary)",
      secondary: "var(--color-secondary)",
      decorative: "var(--color-decorative)",
      "tint-live": "var(--tint-live)",
      "tint-cached": "var(--tint-cached)",
      "sem-green": "var(--sem-green)",
      "sem-orange": "var(--sem-orange)",
    },
    fontFamily: { heading: ["var(--font-heading)"], body: ["var(--font-body)"], mono: ["var(--font-mono)"] },
    fontSize: {
      h1: "var(--text-h1)", h2: "var(--text-h2)", h3: "var(--text-h3)", h4: "var(--text-h4)",
      h5: "var(--text-h5)", h6: "var(--text-h6)", body: "var(--text-body)",
    },
    borderRadius: { none: "0", DEFAULT: "var(--radius)", full: "9999px" },
    borderWidth: { DEFAULT: "1px", 0: "0", 2: "2px" },
  },
};
