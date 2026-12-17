/** Persisted project colors need a concrete CSS color for `<input type="color">`. */
export const DEFAULT_PROJECT_COLOR = "#e4002b";

/** Runtime color strings for canvas/SVG libraries that cannot consume classes. */
export const dsColor = (token: string) => `rgb(var(--ds-${token}))`;

export const resolveDsColor = (color: string) => {
  if (typeof document === 'undefined') return color;
  const match = color.match(/^rgb\(var\((--ds-[^)]+)\)\)$/);
  if (!match) return color;
  const channels = getComputedStyle(document.documentElement).getPropertyValue(match[1]).trim();
  return channels ? `rgb(${channels})` : color;
};

/** Auflösung eines Design-Tokens für Canvas-Zeichnung; `alpha` ergänzt die Deckkraft (0–1). */
export const canvasColor = (token: string, alpha?: number) => {
  const color = resolveDsColor(dsColor(token));
  return alpha === undefined ? color : color.replace(/^rgb\((.*)\)$/, `rgb($1 / ${alpha})`);
};

/** Standardbreite der geöffneten Sidebar in px; die Projektauswahl im Header schließt bündig damit ab. */
export const DEFAULT_SIDEBAR_WIDTH = 336;
