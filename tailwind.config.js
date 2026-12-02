// Colours are theme tokens: each one reads a CSS variable that src/assetboard/static/css/input.css
// sets for the light theme (:root) and the dark theme (:root.dark). Change a colour there, once;
// templates use only these token names and never need a dark: colour variant.
const token = (name) => `rgb(var(--color-${name}) / <alpha-value>)`;

module.exports = {
  darkMode: "class",
  content: ["./src/assetboard/web/templates/**/*.html"],
  theme: {
    extend: {
      colors: {
        canvas: token("canvas"),
        surface: {
          DEFAULT: token("surface"),
          container: {
            low: token("surface-container-low"),
            DEFAULT: token("surface-container"),
            high: token("surface-container-high"),
            highest: token("surface-container-highest"),
          },
        },
        subtle: token("subtle"),
        field: token("field"),
        line: {
          DEFAULT: token("line"),
          strong: token("line-strong"),
        },
        ink: token("ink"),
        muted: token("muted"),
        "sidebar-ink": token("sidebar-ink"),
        primary: {
          DEFAULT: token("primary"),
          hover: token("primary-hover"),
          ink: token("primary-ink"),
          soft: token("primary-soft"),
        },
        "on-primary": token("on-primary"),
        accent: token("accent"),
        "on-accent": token("on-accent"),
        success: {
          DEFAULT: token("success"),
          soft: token("success-soft"),
          strong: token("success-strong"),
          line: token("success-line"),
          tint: token("success-tint"),
          "shade-1": token("success-shade-1"),
          "shade-2": token("success-shade-2"),
          "shade-3": token("success-shade-3"),
        },
        withdrawn: token("withdrawn"),
        danger: {
          DEFAULT: token("danger"),
          soft: token("danger-soft"),
          strong: token("danger-strong"),
          line: token("danger-line"),
          tint: token("danger-tint"),
          "shade-1": token("danger-shade-1"),
          "shade-2": token("danger-shade-2"),
          "shade-3": token("danger-shade-3"),
        },
        warning: {
          soft: token("warning-soft"),
          strong: token("warning-strong"),
          line: token("warning-line"),
        },
        inverse: {
          DEFAULT: token("inverse"),
          link: token("inverse-link"),
        },
        "on-inverse": token("on-inverse"),
      },
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
      },
      boxShadow: {
        card: "0 12px 40px rgba(0, 0, 0, 0.08)",
      },
    },
  },
  plugins: [],
};
