// Number formatting and the chart palette (read from CSS custom properties so light/dark both work).

export function fmt(v: number | null | undefined, digits = 3): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "–";
  const a = Math.abs(v);
  if (a !== 0 && (a >= 1e5 || a < 1e-3)) return v.toExponential(Math.max(0, digits - 1)).replace("e+", "e");
  return String(+v.toPrecision(digits));
}

export function fmtKm(v: number | null | undefined): string {
  return v === null || v === undefined ? "–" : `${fmt(v, 3)} km`;
}

export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Categorical slots in fixed order (validated: adjacent CVD ΔE ≥ 10, normal-vision ΔE ≥ 20). */
export function series(i: number): string {
  return cssVar(`--series-${(i % 8) + 1}`);
}

/** ``#rrggbb`` with opacity ``a`` as an rgba() string (canvas fills). */
export function alpha(hex: string, a: number): string {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex.trim());
  if (!m) return hex;
  return `rgba(${parseInt(m[1], 16)}, ${parseInt(m[2], 16)}, ${parseInt(m[3], 16)}, ${a})`;
}

export interface Theme {
  ink: string;
  ink2: string;
  grid: string;
  axis: string;
  surface: string;
  font: string;
}

export function theme(): Theme {
  return {
    ink: cssVar("--text-primary"),
    ink2: cssVar("--text-secondary"),
    grid: cssVar("--grid"),
    axis: cssVar("--axis"),
    surface: cssVar("--surface-1"),
    font: `12px ${cssVar("--font")}`,
  };
}

export const DASH = [[], [6, 4], [2, 3], [8, 3, 2, 3], [1, 4], [10, 5]] as number[][];

export function toCsv(header: string[], rows: (number | string | null)[][]): string {
  const q = (s: string) => (/[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);
  return [header.map(q).join(","), ...rows.map((r) => r.map((v) => (v === null ? "" : typeof v === "number" ? String(v) : q(v))).join(","))].join("\n") + "\n";
}
