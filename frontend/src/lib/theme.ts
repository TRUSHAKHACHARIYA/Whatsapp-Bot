/**
 * White-label theme. Tailwind's `green` palette reads CSS variables (see
 * globals.css), so changing them recolours the whole app at runtime.
 */
export const DEFAULT_COLOR = "#25D366";

// How far each shade moves from the brand colour towards white or black.
const SHADES: Record<number, [toward: number, amount: number]> = {
  50: [255, 0.93],
  100: [255, 0.84],
  200: [255, 0.7],
  300: [255, 0.5],
  400: [255, 0.25],
  500: [0, 0],
  600: [0, 0.12],
  700: [0, 0.4],
  800: [0, 0.52],
  900: [0, 0.6],
};

export function applyTheme(color?: string | null) {
  const style = document.documentElement.style;
  const custom = color && /^#[0-9a-f]{6}$/i.test(color) && color.toLowerCase() !== DEFAULT_COLOR.toLowerCase();
  for (const [shade, [toward, amount]] of Object.entries(SHADES)) {
    if (!custom) {
      style.removeProperty(`--brand-${shade}`);
      continue;
    }
    const channels = [1, 3, 5].map((i) => {
      const value = parseInt(color.slice(i, i + 2), 16);
      return Math.round(value + (toward - value) * amount);
    });
    style.setProperty(`--brand-${shade}`, channels.join(" "));
  }
}
