import { aliases, mdi } from "vuetify/iconsets/mdi-svg";
import type { ComponentOptions, ComponentPublicInstance } from "vue";
import { createVuetify, type ThemeDefinition } from "vuetify";
import { cspNonce } from "../csp";

// Two themes on the same tokens. Cyan to indigo is the logo's ring; amber is for blind spots
// and warnings only; red is for critical issues; green is for passed.
export const midnight: ThemeDefinition = {
  dark: true,
  colors: {
    background: "#070b14",
    surface: "#0d1424",
    "surface-bright": "#16203a",
    primary: "#22d3ee",
    secondary: "#818cf8",
    accent: "#f59e0b",
    info: "#38bdf8",
    success: "#22c55e",
    warning: "#f59e0b",
    error: "#f87171",
  },
};

export const daylight: ThemeDefinition = {
  dark: false,
  colors: {
    background: "#f4f7fb",
    surface: "#ffffff",
    "surface-bright": "#eef2f9",
    primary: "#0e7490",
    secondary: "#4f46e5",
    accent: "#b45309",
    info: "#0369a1",
    success: "#15803d",
    warning: "#b45309",
    error: "#b91c1c",
  },
  // Vuetify's light-theme secondary text (60%) falls short of WCAG AA on our surfaces.
  variables: { "medium-emphasis-opacity": 0.75, "high-emphasis-opacity": 0.92 },
};

// A spinner is announced as a progress bar, which needs a name. A loading button draws its own and
// takes neither a name nor a default for it, so each spinner without one is named as it appears.
const nameSpinners: ComponentOptions = {
  mounted(this: ComponentPublicInstance) {
    if (this.$options.name !== "VProgressCircular") return;
    const spinner = this.$el as Element;
    if (!spinner.hasAttribute("aria-label")) spinner.setAttribute("aria-label", "Loading");
  },
};

export function createBlindspotVuetify(defaultTheme: "midnight" | "daylight" = "midnight") {
  const nonce = cspNonce();
  const vuetify = createVuetify({
    icons: { defaultSet: "mdi", aliases, sets: { mdi } },
    theme: {
      defaultTheme,
      themes: { midnight, daylight },
      ...(nonce === undefined ? {} : { cspNonce: nonce }),
    },
    defaults: {
      VBtn: { rounded: "lg" },
      VCard: { rounded: "lg" },
    },
  });
  const { install } = vuetify;
  vuetify.install = (app) => {
    install(app);
    app.mixin(nameSpinners);
  };
  return vuetify;
}
