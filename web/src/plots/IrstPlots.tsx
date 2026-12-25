// IRST page plots: detection probability and SNR vs range, noise and clutter budget, range vs false-alarm rate,
// and the source spectrum with the atmosphere and detector response.
import { type ReactElement, useEffect, useMemo, useRef } from "react";
import uPlot from "uplot";
import type { IrstImage, IrstResult, IrstShootout } from "../api";
import { alpha, DASH, fmt, fmtKm, series, theme, toCsv } from "../format";
import { axis, Chart, hline, vline } from "./Chart";
import { Panel } from "./Panel";
import { logSplits } from "./RangePlots";

function decades(min: number, max: number): number[] {
  const out: number[] = [];
  for (let e = Math.ceil(Math.log10(min)); e <= Math.floor(Math.log10(max)); e++) out.push(10 ** e);
  return out;
}

const logAxis: Partial<uPlot.Axis> = { splits: (_u, _i, min, max) => (max / min > 1e3 ? decades(min, max) : logSplits(min, max)), filter: (_u, splits) => splits, values: (_u, vs) => vs.map((v) => (v >= 1e5 || v < 1e-2 ? v.toExponential(0).replace("e+", "e") : fmt(v, 2))) };

interface Line {
  label: string;
  y: (number | null)[];
  color: number;
  dash?: number;
  width?: number;
}

function LinePlot({ id, x, lines, xLabel, yLabel, logX = false, logY = false, yRange, height = 200, themeKey, hlines = [], vlines = [] }: {
  id: string;
  x: number[];
  lines: Line[];
  xLabel: string;
  yLabel: string;
  logX?: boolean;
  logY?: boolean;
  yRange?: [number, number];
  height?: number;
  themeKey: string;
  hlines?: { y: number; label?: string }[];
  vlines?: { x: number; label?: string }[];
}) {
  const data = useMemo(() => [x, ...lines.map((l) => l.y)] as uPlot.AlignedData, [x, lines]);
  const sig = `${id}|${themeKey}|${logX}|${logY}|${lines.map((l) => l.label).join(",")}`;
  const ov = useMemo(() => ({ hlines, vlines }), [hlines, vlines]);
  const build = (w: number, h: number): uPlot.Options => {
    const t = theme();
    return {
      width: w,
      height: h,
      cursor: { drag: { x: false, y: false }, points: { size: 8 } },
      legend: { live: true },
      scales: { x: { time: false, distr: logX ? 3 : 1, range: (_u, a, b) => [a, b] }, y: logY ? { distr: 3, range: (_u, a, b) => [Math.max(a, b * 1e-5), b * 1.5] } : { range: yRange ?? ((_u, a, b) => [a, b]) } },
      axes: [axis(t, xLabel, logX ? logAxis : {}), axis(t, yLabel, logY ? { size: 64, ...logAxis } : { size: 56 })],
      series: [
        { label: xLabel.replace(/\s*\(.*\)/, ""), value: (_u, v) => fmt(v, 4) },
        ...lines.map((l) => ({ label: l.label, stroke: series(l.color), width: l.width ?? 2, dash: DASH[l.dash ?? 0], spanGaps: false, value: (_u: uPlot, v: number | null) => fmt(v, 3) })),
      ],
      hooks: {
        draw: [
          (u) => {
            for (const h of ov.hlines) hline(u, h.y, "y", t.axis, [4, 4], h.label);
            for (const v of ov.vlines) vline(u, v.x, t.ink2, [4, 4], v.label, 14);
          },
        ],
      },
    };
  };
  return <Chart signature={sig} build={build} data={data} height={height} ariaLabel={`${yLabel} versus ${xLabel}`} redrawKey={JSON.stringify(ov)} />;
}

/** size of a signed series, for the log axes: a source darker than its background has a negative signal */
const size = (y: (number | null)[]) => y.map((v) => (v === null || v === 0 ? null : Math.abs(v)));
const isDarker = (y: (number | null)[]) => y.some((v) => v !== null && v < 0);
const farLabel = (f: number) => `${+f.toPrecision(2)} /h`;

export function IrstPdPlot({ res, themeKey }: { res: IrstResult; themeKey: string }) {
  const h = res.headline;
  const base = res.pd_far.reduce((a, b) => (Math.abs(Math.log(b.far_per_hour / h.far_check_per_hour)) < Math.abs(Math.log(a.far_per_hour / h.far_check_per_hour)) ? b : a), res.pd_far[0]);
  const lines = useMemo<Line[]>(() => res.pd_far.map((p, i) => ({ label: `Pd, ${farLabel(p.far_per_hour)}`, y: p.pd, color: i, width: p === base ? 3 : 1.5 })), [res, base]);
  const snr = useMemo<Line[]>(() => [{ label: "SNR", y: size(res.snr), color: 0 }], [res]);
  const csv = () => toCsv(["range_km", "snr", ...res.pd_far.map((p) => `pd_${farLabel(p.far_per_hour)}`)], res.ranges_km.map((r, i) => [r, res.snr[i], ...res.pd_far.map((p) => p.pd[i])]));
  return (
    <Panel
      id="irst-pd"
      title="1 · Detection probability vs range, at several false-alarm rates"
      csv={csv}
      note={
        <>
          Pd = P(≥ {res.confirm.m} of {res.confirm.n} looks fire), each look firing with Q(k − |SNR|), since a source darker than its background is found as well as a brighter one. The thick curve is your false-alarm rate: k = {fmt(h.threshold_sigma, 3)} σ (per-look Pfa {fmt(h.pfa_look, 3)}).
          {res.fluctuation_sigma > 0 && <> Intensity fluctuation: log-normal, sd(ln) = {fmt(res.fluctuation_sigma, 2)}, one draw per dwell.</>} Pd 0.9 at <b data-testid="irst-r90">{crossText(h.r90)}</b> · Pd 0.5 at <b data-testid="irst-r50">{crossText(h.r50)}</b>. Gaussian noise tail assumed, so Pd is optimistic.
          {isDarker(res.snr) && <> <b data-testid="irst-darker">At some ranges the source is darker than its background;</b> the SNR plot shows the size of the difference.</>}
        </>
      }
    >
      <LinePlot id="irst-pd" x={res.ranges_km} lines={lines} xLabel="Slant range (km)" yLabel="Probability of detection" logX yRange={[0, 1.02]} themeKey={themeKey} hlines={[{ y: 0.9 }, { y: 0.5 }]} height={200} />
      <LinePlot id="irst-snr" x={res.ranges_km} lines={snr} xLabel="Slant range (km)" yLabel="Peak-pixel SNR (single look)" logX logY themeKey={themeKey} hlines={[{ y: h.threshold_sigma, label: `threshold ${fmt(h.threshold_sigma, 3)} σ` }]} height={190} />
    </Panel>
  );
}

export function crossText(c: { value_km: number | null; status: string }): string {
  if (c.status === "within") return fmtKm(c.value_km);
  if (c.status === "beyond") return `> ${fmtKm(c.value_km)}`;
  return "below the shortest range";
}

export function IrstBudgetPlot({ res, themeKey }: { res: IrstResult; themeKey: string }) {
  const lines = useMemo<Line[]>(
    () => [
      { label: "signal (peak pixel)", y: size(res.signal_e), color: 0, width: 3 },
      { label: "background shot", y: res.sigma_shot, color: 1 },
      { label: "dark shot", y: res.sigma_dark, color: 2 },
      { label: "read", y: res.sigma_read, color: 3 },
      { label: "fixed pattern", y: res.sigma_fpn, color: 4 },
      { label: "structured clutter", y: res.sigma_clutter.map((v) => (v === null || v <= 0 ? null : v)), color: 5 },
      ...(res.sigma_edge.some((v) => v !== null && v > 0) ? [{ label: "cloud-edge clutter", y: res.sigma_edge.map((v) => (v === null || v <= 0 ? null : v)), color: 7, dash: 2 }] : []),
      { label: "total noise", y: res.sigma_noise, color: 6, dash: 1, width: 2 },
    ],
    [res],
  );
  const scr = useMemo<Line[]>(() => [{ label: "SCR (signal / clutter)", y: size(res.scr), color: 5 }], [res]);
  const hasClutter = res.scr.some((v) => v !== null);
  const csv = () =>
    toCsv(["range_km", "signal_e", "sigma_shot", "sigma_dark", "sigma_read", "sigma_fpn", "sigma_quant", "sigma_clutter", "sigma_noise", "scr", "psf_fraction", "t_int_ms", "elevation_deg"],
      res.ranges_km.map((r, i) => [r, res.signal_e[i], res.sigma_shot[i], res.sigma_dark[i], res.sigma_read[i], res.sigma_fpn[i], res.sigma_quant[i], res.sigma_clutter[i], res.sigma_noise[i], res.scr[i], res.frac[i], res.t_int_ms[i], res.elevation_deg[i]]));
  return (
    <Panel
      id="irst-budget"
      title="2 · Signal, noise and clutter (electrons per look)"
      csv={csv}
      note={<>Signal is what the point source adds to the brightest pixel: its own electrons less those of the background it hides (after the PSF fraction, about {fmt(res.frac.find((v) => v !== null) ?? null, 2)} here). Noise terms add in quadrature; structured clutter is not reduced by averaging frames. Where the signal line crosses the clutter line the search turns clutter-limited.</>}
    >
      <LinePlot id="irst-budget" x={res.ranges_km} lines={lines} xLabel="Slant range (km)" yLabel="Electrons" logX logY themeKey={themeKey} height={230} />
      {hasClutter && <LinePlot id="irst-scr" x={res.ranges_km} lines={scr} xLabel="Slant range (km)" yLabel="Signal-to-clutter ratio" logX logY themeKey={themeKey} height={150} />}
    </Panel>
  );
}

export function IrstFarPlot({ res, themeKey }: { res: IrstResult; themeKey: string }) {
  const x = useMemo(() => res.range_vs_far.map((r) => r.far_per_hour), [res]);
  const lines = useMemo<Line[]>(
    () => [
      { label: "range at Pd 0.9", y: res.range_vs_far.map((r) => (r.r90.status === "never" ? null : r.r90.value_km)), color: 0 },
      { label: "range at Pd 0.5", y: res.range_vs_far.map((r) => (r.r50.status === "never" ? null : r.r50.value_km)), color: 1, dash: 1 },
    ],
    [res],
  );
  const csv = () => toCsv(["false_alarms_per_hour", "range_pd90_km", "status90", "range_pd50_km", "status50"], res.range_vs_far.map((r) => [r.far_per_hour, r.r90.value_km, r.r90.status, r.r50.value_km, r.r50.status]));
  return (
    <Panel id="irst-far" title="3 · Detection range vs allowed false-alarm rate" csv={csv}
      note="Each point re-solves the per-look threshold for that false-alarm rate. A flat line means the range is set by the atmosphere or the longest range swept, not by the threshold.">
      <LinePlot id="irst-far" x={x} lines={lines} xLabel="False alarms allowed (per hour)" yLabel="Detection range (km)" logX themeKey={themeKey} height={200} vlines={[{ x: res.headline.far_check_per_hour, label: "chosen" }]} />
    </Panel>
  );
}

export function IrstSpectrumPlot({ res, themeKey }: { res: IrstResult; themeKey: string }) {
  const s = res.spectra;
  const inten = useMemo<Line[]>(() => (s ? [
    { label: "source intensity", y: s.intensity_w_sr_per_um, color: 0 },
    { label: "received (× τ)", y: s.intensity_w_sr_per_um.map((v, i) => v * s.tau[i]), color: 1, dash: 1 },
  ] : []), [s]);
  const tr = useMemo<Line[]>(() => (s ? [
    { label: "path transmittance", y: s.tau, color: 2 },
    { label: "detector response (filter × QE)", y: s.response, color: 3, dash: 1 },
  ] : []), [s]);
  if (!s) return <Panel id="irst-spectrum" title="4 · Source spectrum and atmosphere"><p className="empty">No valid range.</p></Panel>;
  const csv = () => toCsv(["wavelength_um", "intensity_w_sr_um", "transmittance", "response"], s.lam_um.map((l, i) => [l, s.intensity_w_sr_per_um[i], s.tau[i], s.response[i]]));
  return (
    <Panel id="irst-spectrum" title={`4 · Source spectrum and atmosphere at ${fmtKm(s.range_km)}`} csv={csv}
      note="Intensity I = ε A B(T) per µm, plus the sky and sun light the source reflects, the same source seen through the path at this range, and the band the detector actually uses. The signal is the integral of intensity × transmittance × response ÷ (R² · photon energy), less the light from the background the source hides.">
      <LinePlot id="irst-int" x={s.lam_um} lines={inten} xLabel="Wavelength (µm)" yLabel="Intensity (W sr⁻¹ µm⁻¹)" logY themeKey={themeKey} height={190} />
      <LinePlot id="irst-tau" x={s.lam_um} lines={tr} xLabel="Wavelength (µm)" yLabel="Transmittance / response" yRange={[0, 1.02]} themeKey={themeKey} height={170} />
    </Panel>
  );
}

export function IrstCumPlot({ res, themeKey }: { res: IrstResult; themeKey: string }) {
  const K = res.headline.cumulative_scans;
  const lines = useMemo<Line[]>(() => res.pd_cum.map((p, i) => ({ label: `${p.scans} scan${p.scans === 1 ? "" : "s"}`, y: p.pd, color: i, width: p.scans === K ? 3 : 1.5 })), [res, K]);
  const cd = res.cum_detail;
  const tl = useMemo<Line[]>(() => [{ label: `cumulative Pd at ${fmtKm(cd.range_km)}`, y: cd.pd, color: 0 }], [cd]);
  const csv = () => toCsv(["range_km", ...res.pd_cum.map((p) => `pd_${p.scans}_scans`)], res.ranges_km.map((r, i) => [r, ...res.pd_cum.map((p) => p.pd[i])]));
  const s = res.scan;
  return (
    <Panel
      id="irst-cum"
      title="5 · Cumulative detection over repeated scans"
      csv={csv}
      note={
        <>
          Cumulative Pd = 1 − (1 − Pd)^k for k independent scans of the same field; the target is assumed not to move. Revisit time {fmt(s.revisit_s, 3)} s, so {K} scans take {fmt(K * s.revisit_s, 3)} s; Pd 0.9 within {K} scans at{" "}
          <b data-testid="irst-r90cum">{crossText(res.headline.r90_cum)}</b>.
        </>
      }
    >
      <LinePlot id="irst-cum" x={res.ranges_km} lines={lines} xLabel="Slant range (km)" yLabel="Cumulative Pd" logX yRange={[0, 1.02]} themeKey={themeKey} hlines={[{ y: 0.9 }]} height={190} />
      <LinePlot id="irst-cumtime" x={cd.time_s} lines={tl} xLabel="Time (s)" yLabel="Cumulative Pd" yRange={[0, 1.02]} themeKey={themeKey} hlines={[{ y: 0.9 }]} height={150} />
    </Panel>
  );
}

/** Field of regard, field-of-view tiles and the sun (with its exclusion circle) in azimuth and elevation. */
export function IrstScanPanel({ res, azCenter, elCenter }: { res: IrstResult; azCenter: number; elCenter: number }) {
  const s = res.scan;
  const sun = res.sun;
  const wrap = (a: number) => ((((a - azCenter) % 360) + 540) % 360) - 180;       // azimuth relative to the look azimuth, -180..180
  const halfAz = Math.max(s.for_az_deg / 2, s.fov_deg[0] / 2, 8) * 1.15;
  const halfAzV = Math.min(180, halfAz);
  const halfEl = Math.max(s.for_el_deg / 2, s.fov_deg[1] / 2, 4) * 1.4;
  const W = 520, H = 250, pad = 34;
  const X = (a: number) => pad + ((a + halfAzV) / (2 * halfAzV)) * (W - 2 * pad);
  const Y = (e: number) => H - pad - ((e - (elCenter - halfEl)) / (2 * halfEl)) * (H - 2 * pad);
  const tiles: ReactElement[] = [];
  const pitchAz = s.fov_deg[0] * (s.mode === "staring" ? 1 : s.n_az > 1 ? (s.for_az_deg - s.fov_deg[0]) / (s.n_az - 1) / s.fov_deg[0] : 1);
  const pitchEl = s.n_el > 1 ? (s.for_el_deg - s.fov_deg[1]) / (s.n_el - 1) : s.fov_deg[1];
  if (s.mode === "step_stare" && s.n_az * s.n_el <= 600) {
    for (let j = 0; j < s.n_el; j++)
      for (let i = 0; i < s.n_az; i++) {
        const a0 = -s.for_az_deg / 2 + i * pitchAz;
        const e0 = elCenter - s.for_el_deg / 2 + j * pitchEl;
        tiles.push(<rect key={`${i}-${j}`} x={X(a0)} y={Y(e0 + s.fov_deg[1])} width={Math.max(1, X(a0 + s.fov_deg[0]) - X(a0))} height={Math.max(1, Y(e0) - Y(e0 + s.fov_deg[1]))} fill="none" stroke="var(--series-1)" strokeWidth={0.8} opacity={0.7} />);
      }
  } else if (s.mode === "panoramic") {
    for (let j = 0; j < s.n_el; j++) {
      const e0 = elCenter - s.for_el_deg / 2 + j * pitchEl;
      tiles.push(<rect key={j} x={X(-s.for_az_deg / 2)} y={Y(e0 + s.fov_deg[1])} width={X(s.for_az_deg / 2) - X(-s.for_az_deg / 2)} height={Math.max(1, Y(e0) - Y(e0 + s.fov_deg[1]))} fill="var(--series-1)" opacity={0.18} />);
    }
  }
  const sx = X(wrap(sun.az_deg)), sy = Y(sun.el_deg);
  const rx = (sun.exclusion_deg / (2 * halfAzV)) * (W - 2 * pad), ry = (sun.exclusion_deg / (2 * halfEl)) * (H - 2 * pad);
  return (
    <Panel
      id="irst-scan"
      title="6 · Search pattern, timing and sun"
      note={
        <>
          {s.mode === "staring" ? "One fixed field of view." : s.mode === "step_stare" ? `${s.n_az} × ${s.n_el} tiles, each held for the ${s.n_eff}-look window.` : `${s.n_el} elevation bar${s.n_el === 1 ? "" : "s"} swept in azimuth.`}{" "}
          Dwell {fmt(s.dwell_s * 1e3, 3)} ms ({s.looks_available} looks available, {s.n_eff} used), revisit <b data-testid="irst-revisit">{fmt(s.revisit_s, 3)} s</b>
          {s.t_smear_s !== null && <>, smear-limited integration ≤ {fmt(s.t_smear_s * 1e3, 3)} ms</>}. False alarms per scan: {fmt(res.headline.far_per_scan, 3)}.{" "}
          <span data-testid="irst-sun" className={sun.warn ? "warn-text" : ""}>
            {sun.warn ? "⚠ " : ""}Sun {fmt(sun.separation_deg, 3)}° from the {s.mode === "staring" ? "field of view" : "field of regard"} (exclusion {fmt(sun.exclusion_deg, 3)}°).
          </span>
        </>
      }
    >
      <svg className="export" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Field of regard, field of view tiles and sun position" xmlns="http://www.w3.org/2000/svg">
        <rect x={0} y={0} width={W} height={H} fill="var(--surface-1)" />
        <rect x={X(-Math.min(s.for_az_deg, 360) / 2)} y={Y(elCenter + s.for_el_deg / 2)} width={X(Math.min(s.for_az_deg, 360) / 2) - X(-Math.min(s.for_az_deg, 360) / 2)} height={Y(elCenter - s.for_el_deg / 2) - Y(elCenter + s.for_el_deg / 2)} fill="none" stroke="var(--text-secondary)" strokeDasharray="5 4" />
        {tiles}
        {s.mode === "staring" && <rect x={X(-s.fov_deg[0] / 2)} y={Y(elCenter + s.fov_deg[1] / 2)} width={Math.max(2, X(s.fov_deg[0] / 2) - X(-s.fov_deg[0] / 2))} height={Math.max(2, Y(elCenter - s.fov_deg[1] / 2) - Y(elCenter + s.fov_deg[1] / 2))} fill="var(--series-1)" opacity={0.5} />}
        <line x1={pad} y1={Y(0)} x2={W - pad} y2={Y(0)} stroke="var(--axis)" strokeDasharray="2 3" />
        <ellipse cx={sx} cy={sy} rx={rx} ry={ry} fill={sun.warn ? "rgba(224,120,0,0.18)" : "none"} stroke={sun.warn ? "#c05800" : "var(--text-secondary)"} strokeDasharray="4 3" />
        <circle cx={sx} cy={sy} r={5} fill="#e0a000" stroke="var(--text-primary)" />
        <text x={sx + 8} y={sy - 8} fontSize={11} fill="var(--text-primary)">sun</text>
        <text x={W / 2} y={H - 6} fontSize={11} textAnchor="middle" fill="var(--text-secondary)">azimuth relative to look direction (°)</text>
        <text x={12} y={H / 2} fontSize={11} transform={`rotate(-90 12 ${H / 2})`} textAnchor="middle" fill="var(--text-secondary)">elevation (°)</text>
        <text x={pad} y={H - pad + 14} fontSize={10} fill="var(--text-secondary)">{fmt(-halfAzV, 3)}</text>
        <text x={W - pad} y={H - pad + 14} fontSize={10} textAnchor="end" fill="var(--text-secondary)">{fmt(halfAzV, 3)}</text>
        <text x={pad - 4} y={Y(elCenter + halfEl) + 10} fontSize={10} textAnchor="end" fill="var(--text-secondary)">{fmt(elCenter + halfEl, 3)}</text>
        <text x={pad - 4} y={Y(elCenter - halfEl)} fontSize={10} textAnchor="end" fill="var(--text-secondary)">{fmt(elCenter - halfEl, 3)}</text>
      </svg>
    </Panel>
  );
}

export function IrstShootoutPanel({ data, busy, onRun, themeKey }: { data: IrstShootout | null; busy: boolean; onRun: () => void; themeKey: string }) {
  const ok = (data?.bands ?? []).filter((b) => b.ranges_km && b.pd);
  const lines = useMemo<Line[]>(() => ok.map((b, i) => ({ label: b.band, y: b.pd!, color: i })), [data]); // eslint-disable-line react-hooks/exhaustive-deps
  const csv = () => toCsv(["band", "range_pd90_km", "range_pd50_km"], (data?.bands ?? []).map((b) => [b.band, b.r90?.value_km ?? null, b.r50?.value_km ?? null]));
  return (
    <Panel
      id="irst-shootout"
      title="7 · Band comparison (same source, geometry and settings)"
      csv={data ? csv : undefined}
      note={
        <>
          Re-runs the search in each band preset (generic detector-family defaults: band, QE, dark current, read noise, well) with everything else unchanged.{" "}
          <button type="button" className="small" data-testid="irst-shootout-run" disabled={busy} onClick={onRun}>
            {busy ? "Computing…" : data ? "Recompute" : "Compare bands"}
          </button>
        </>
      }
    >
      {data && (
        <>
          <table className="shootout" data-testid="irst-shootout-table">
            <thead>
              <tr>
                <th>Band</th>
                <th>Range at Pd 0.9</th>
                <th>Range at Pd 0.5</th>
              </tr>
            </thead>
            <tbody>
              {data.bands.map((b) => (
                <tr key={b.band}>
                  <td>{b.label}</td>
                  <td>{b.error ? b.error : b.r90 ? crossText(b.r90) : ""}</td>
                  <td>{b.r50 ? crossText(b.r50) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {ok.length > 0 && ok[0].ranges_km && <LinePlot id="irst-shoot" x={ok[0].ranges_km} lines={lines} xLabel="Slant range (km)" yLabel="Probability of detection" logX yRange={[0, 1.02]} themeKey={themeKey} height={190} />}
        </>
      )}
    </Panel>
  );
}

function drawImage(cv: HTMLCanvasElement, a: number[][], lo: number, hi: number, im: IrstImage, marks: boolean) {
  const n = im.size, S = 5;
  cv.width = n * S;
  cv.height = n * S;
  const ctx = cv.getContext("2d")!;
  const img = ctx.createImageData(n, n);
  for (let j = 0; j < n; j++)
    for (let i = 0; i < n; i++) {
      const v = Math.max(0, Math.min(1, (a[j][i] - lo) / (hi - lo)));
      const k = 4 * (j * n + i);
      img.data[k] = img.data[k + 1] = img.data[k + 2] = Math.round(255 * Math.sqrt(v));
      img.data[k + 3] = 255;
    }
  const off = document.createElement("canvas");
  off.width = off.height = n;
  off.getContext("2d")!.putImageData(img, 0, 0);
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(off, 0, 0, n * S, n * S);
  if (marks) {
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#e0a000";
    const [sy, sx] = im.source_pixel;
    ctx.beginPath();
    ctx.arc((sx + 0.5) * S, (sy + 0.5) * S, 4 * S, 0, 2 * Math.PI);
    ctx.stroke();
    ctx.strokeStyle = "#e03030";
    for (const [j, i] of im.false_pixels) ctx.strokeRect(i * S - 1, j * S - 1, S + 2, S + 2);
  }
}

export function IrstImagePanel({ im, seed, onSeed, error }: { im: IrstImage | null; seed: number; onSeed: (s: number) => void; error: string | null }) {
  const a = useRef<HTMLCanvasElement>(null);
  const b = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (!im || !a.current || !b.current) return;
    const flat = im.frame_e.flat().slice().sort((x, y) => x - y);
    drawImage(a.current, im.frame_e, flat[Math.floor(0.01 * flat.length)], flat[Math.floor(0.999 * flat.length)], im, false);
    drawImage(b.current, im.z, -3, Math.max(im.threshold_sigma + 1, im.peak_z + 0.5), im, true);
  }, [im]);
  return (
    <Panel
      id="irst-image"
      title="8 · Synthetic look at one range (64 × 64 pixels)"
      note={
        <>
          One random draw of the statistics the Pd calculation assumes, at the range of the spectrum panel. Left: frame in electrons (background, clutter, noise, source). Right: detection statistic, the local-mean-subtracted
          frame over the model's total noise; the yellow circle marks the source, red boxes mark pixels beyond the threshold of {im ? fmt(im.threshold_sigma, 3) : "…"} σ elsewhere.{" "}
          <button type="button" className="small" data-testid="irst-image-new" onClick={() => onSeed(seed + 1)}>
            New draw
          </button>
        </>
      }
    >
      {error && <p className="empty">{error}</p>}
      {im && (
        <>
          <div className="img-pair">
            <canvas ref={a} className="export pixelated image" role="img" aria-label="Synthetic frame in electrons" data-testid="irst-frame" />
            <canvas ref={b} className="export pixelated image" role="img" aria-label="Synthetic detection statistic" data-testid="irst-zimage" />
          </div>
          <p className="note" data-testid="irst-image-stats">
            Source peak statistic {fmt(im.peak_z, 3)} σ in this draw (the model's mean SNR is {fmt(im.model_snr, 3)}
            {im.fluctuation_factor !== 1 ? `; this draw's intensity factor is ${fmt(im.fluctuation_factor, 3)}` : ""}). Other pixels beyond threshold (either sign): {im.false_pixels.length} (expected {fmt(im.expected_false_pixels, 2)} per look).
            Pixel scale {fmt(im.ifov_urad, 3)} µrad; {im.n_looks_note}.
          </p>
          <ul className="amber-list" data-testid="irst-image-notices">
            {im.notices.map((n, i) => (
              <li key={i}>
                <b>⚠ {n.module}</b>: {n.reason}
              </li>
            ))}
          </ul>
        </>
      )}
    </Panel>
  );
}

export { alpha };
