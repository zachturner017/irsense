// Plot 2: radiometric budget in electrons at the chosen range — charge in the well, the target
// contrast from no atmosphere to the aperture, and the noise terms.  SVG with resolved colours so
// the PNG export matches the screen.
import type { Budget, Detail } from "../api";
import { cssVar, fmt, series, toCsv } from "../format";
import { Panel } from "./Panel";

const W = 560;
const LABEL = 170;
const BAR = 16;
const GAP = 8;

interface Row {
  label: string;
  from: number;
  to: number;
  color: string;
  value: string;
  hatch?: boolean;
}

function Section({ title, rows, max, y0, ink, ink2, grid, fontFamily }: { title: string; rows: Row[]; max: number; y0: number; ink: string; ink2: string; grid: string; fontFamily: string }) {
  const sx = (v: number) => LABEL + ((W - LABEL - 90) * v) / (max || 1);
  return (
    <g fontFamily={fontFamily}>
      <text x={0} y={y0 + 12} fontSize={12} fontWeight={600} fill={ink}>
        {title}
      </text>
      <line x1={sx(0)} x2={sx(0)} y1={y0 + 18} y2={y0 + 22 + rows.length * (BAR + GAP)} stroke={grid} />
      {rows.map((r, i) => {
        const y = y0 + 22 + i * (BAR + GAP);
        const a = sx(Math.min(r.from, r.to)),
          b = sx(Math.max(r.from, r.to));
        return (
          <g key={r.label}>
            <text x={LABEL - 8} y={y + BAR - 4} fontSize={11} textAnchor="end" fill={ink2}>
              {r.label}
            </text>
            <rect x={a} y={y} width={Math.max(1, b - a)} height={BAR} rx={2} fill={r.color} opacity={r.hatch ? 0.45 : 1} />
            <text x={b + 6} y={y + BAR - 4} fontSize={11} fill={ink}>
              {r.value}
            </text>
          </g>
        );
      })}
    </g>
  );
}

export function rowsFor(b: Budget, threshold: number) {
  const c = b.charge;
  let acc = 0;
  const stack = (label: string, v: number, i: number): Row => {
    const r = { label, from: acc, to: acc + v, color: series(i), value: `${fmt(v, 3)} e⁻` };
    acc += v;
    return r;
  };
  const charge = [
    stack("scene background", c.scene_background, 0),
    stack("path radiance", c.path_radiance, 1),
    stack("optics self-emission", c.optics_emission, 2),
    stack("dark current", c.dark, 3),
  ];
  charge.push({ label: "total / full well", from: 0, to: c.total, color: cssVar("--text-secondary"), value: `${fmt(c.total, 3)} of ${fmt(c.full_well, 3)} e⁻ (${fmt((100 * c.total) / c.full_well, 3)} %)` });
  const k = b.contrast;
  const vac = Math.abs(k.no_atmosphere),
    ap = Math.abs(k.at_aperture);
  const contrast: Row[] = [
    { label: "contrast, no atmosphere", from: 0, to: vac, color: series(0), value: `${fmt(k.no_atmosphere, 3)} e⁻` },
    { label: "− atmospheric loss", from: ap, to: vac, color: series(7), value: `${fmt(-k.atmospheric_loss, 3)} e⁻`, hatch: true },
    { label: "contrast at aperture", from: 0, to: ap, color: series(0), value: `${fmt(k.at_aperture, 3)} e⁻` },
    { label: "noise σ (total)", from: 0, to: b.noise.total, color: cssVar("--text-primary"), value: `${fmt(b.noise.total, 3)} e⁻ → SNR ${fmt(b.snr, 3)}` },
    { label: `threshold ${fmt(threshold, 3)} σ`, from: 0, to: threshold * b.noise.total, color: cssVar("--text-secondary"), value: `${fmt(threshold * b.noise.total, 3)} e⁻`, hatch: true },
  ];
  const n = b.noise;
  const noise: Row[] = [
    { label: "background shot", from: 0, to: n.shot, color: series(0), value: `${fmt(n.shot, 3)} e⁻` },
    { label: "dark-current shot", from: 0, to: n.dark_shot, color: series(1), value: `${fmt(n.dark_shot, 3)} e⁻` },
    { label: "read", from: 0, to: n.read, color: series(2), value: `${fmt(n.read, 3)} e⁻` },
    { label: "quantisation", from: 0, to: n.quantisation, color: series(3), value: `${fmt(n.quantisation, 3)} e⁻` },
    { label: "residual FPN", from: 0, to: n.fpn, color: series(4), value: `${fmt(n.fpn, 3)} e⁻` },
    { label: "total (root-sum-square)", from: 0, to: n.total, color: cssVar("--text-primary"), value: `${fmt(n.total, 3)} e⁻` },
  ];
  return { charge, contrast, noise };
}

export function WaterfallPlot({ detail, threshold }: { detail: Detail | undefined; threshold: number }) {
  const b = detail?.budget;
  if (!detail || !detail.valid || !b) {
    return (
      <Panel id="budget" title="2 · Radiometric budget (electrons)">
        <p className="empty">{detail && !detail.valid ? `No line of sight at ${fmt(detail.range_km, 3)} km (shorter than the sensor altitude).` : "Waiting for a result…"}</p>
      </Panel>
    );
  }
  const { charge, contrast, noise } = rowsFor(b, threshold);
  const ink = cssVar("--text-primary"),
    ink2 = cssVar("--text-secondary"),
    grid = cssVar("--axis"),
    font = cssVar("--font");
  const h1 = 22 + charge.length * (BAR + GAP) + 14;
  const h2 = 22 + contrast.length * (BAR + GAP) + 14;
  const h3 = 22 + noise.length * (BAR + GAP);
  const H = h1 + h2 + h3 + 4;
  const maxContrast = Math.max(...contrast.map((r) => Math.max(r.from, r.to)));
  const maxNoise = Math.max(...noise.map((r) => r.to));
  const csv = () =>
    toCsv(
      ["section", "item", "electrons"],
      [
        ...Object.entries(b.charge).map(([k, v]) => ["charge", k, v] as [string, string, number]),
        ...Object.entries(b.contrast).map(([k, v]) => ["contrast", k, v] as [string, string, number]),
        ...Object.entries(b.noise).map(([k, v]) => ["noise_rms", k, v] as [string, string, number]),
        ["result", "snr", b.snr],
        ["result", "t_int_ms", b.t_int_ms],
        ["result", "peak_pixel_fraction", b.peak_pixel_fraction],
        ["result", "range_km", detail.range_km],
      ],
    );
  return (
    <Panel
      id="budget"
      title={`2 · Radiometric budget at ${fmt(detail.range_km, 3)} km (electrons per frame)`}
      csv={csv}
      note={
        <>
          Integration {fmt(b.t_int_ms, 3)} ms × {b.frames} frame{b.frames > 1 ? "s" : ""}; the peak pixel holds {fmt(100 * b.peak_pixel_fraction, 3)} % of the target's
          contrast after blur. SNR = contrast at aperture ÷ total noise = <b data-testid="budget-snr">{fmt(b.snr, 4)}</b>.
        </>
      }
    >
      <svg className="export waterfall" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Electron budget bars" xmlns="http://www.w3.org/2000/svg">
        <Section title="Charge in the well" rows={charge} max={Math.max(b.charge.full_well, b.charge.total)} y0={0} ink={ink} ink2={ink2} grid={grid} fontFamily={font} />
        <Section title="Target contrast (peak pixel)" rows={contrast} max={maxContrast} y0={h1} ink={ink} ink2={ink2} grid={grid} fontFamily={font} />
        <Section title="Noise, electrons rms" rows={noise} max={maxNoise} y0={h1 + h2} ink={ink} ink2={ink2} grid={grid} fontFamily={font} />
      </svg>
    </Panel>
  );
}
