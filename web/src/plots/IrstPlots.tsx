// IRST page plots: detection probability and SNR vs range, noise and clutter budget, range vs false-alarm rate,
// and the source spectrum with the atmosphere and detector response.
import { useMemo } from "react";
import uPlot from "uplot";
import type { IrstResult } from "../api";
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

const farLabel = (f: number) => `${+f.toPrecision(2)} /h`;

export function IrstPdPlot({ res, themeKey }: { res: IrstResult; themeKey: string }) {
  const h = res.headline;
  const base = res.pd_far.reduce((a, b) => (Math.abs(Math.log(b.far_per_hour / h.far_check_per_hour)) < Math.abs(Math.log(a.far_per_hour / h.far_check_per_hour)) ? b : a), res.pd_far[0]);
  const lines = useMemo<Line[]>(() => res.pd_far.map((p, i) => ({ label: `Pd, ${farLabel(p.far_per_hour)}`, y: p.pd, color: i, width: p === base ? 3 : 1.5 })), [res, base]);
  const snr = useMemo<Line[]>(() => [{ label: "SNR", y: res.snr, color: 0 }], [res]);
  const csv = () => toCsv(["range_km", "snr", ...res.pd_far.map((p) => `pd_${farLabel(p.far_per_hour)}`)], res.ranges_km.map((r, i) => [r, res.snr[i], ...res.pd_far.map((p) => p.pd[i])]));
  return (
    <Panel
      id="irst-pd"
      title="1 · Detection probability vs range, at several false-alarm rates"
      csv={csv}
      note={
        <>
          Pd = P(≥ {res.confirm.m} of {res.confirm.n} looks fire), each look firing with Q(k − SNR). The thick curve is your false-alarm rate: k = {fmt(h.threshold_sigma, 3)} σ (per-look Pfa {fmt(h.pfa_look, 3)}).
          Pd 0.9 at <b data-testid="irst-r90">{crossText(h.r90)}</b> · Pd 0.5 at <b data-testid="irst-r50">{crossText(h.r50)}</b>. Gaussian noise tail assumed, so Pd is optimistic.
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
      { label: "signal (peak pixel)", y: res.signal_e, color: 0, width: 3 },
      { label: "background shot", y: res.sigma_shot, color: 1 },
      { label: "dark shot", y: res.sigma_dark, color: 2 },
      { label: "read", y: res.sigma_read, color: 3 },
      { label: "fixed pattern", y: res.sigma_fpn, color: 4 },
      { label: "structured clutter", y: res.sigma_clutter.map((v) => (v === null || v <= 0 ? null : v)), color: 5 },
      { label: "total noise", y: res.sigma_noise, color: 6, dash: 1, width: 2 },
    ],
    [res],
  );
  const scr = useMemo<Line[]>(() => [{ label: "SCR (signal / clutter)", y: res.scr, color: 5 }], [res]);
  const hasClutter = res.scr.some((v) => v !== null);
  const csv = () =>
    toCsv(["range_km", "signal_e", "sigma_shot", "sigma_dark", "sigma_read", "sigma_fpn", "sigma_quant", "sigma_clutter", "sigma_noise", "scr", "psf_fraction", "t_int_ms", "elevation_deg"],
      res.ranges_km.map((r, i) => [r, res.signal_e[i], res.sigma_shot[i], res.sigma_dark[i], res.sigma_read[i], res.sigma_fpn[i], res.sigma_quant[i], res.sigma_clutter[i], res.sigma_noise[i], res.scr[i], res.frac[i], res.t_int_ms[i], res.elevation_deg[i]]));
  return (
    <Panel
      id="irst-budget"
      title="2 · Signal, noise and clutter (electrons per look)"
      csv={csv}
      note={<>Signal is the point source's electrons in the brightest pixel (after the PSF fraction, about {fmt(res.frac.find((v) => v !== null) ?? null, 2)} here). Noise terms add in quadrature; structured clutter is not reduced by averaging frames. Where the signal line crosses the clutter line the search turns clutter-limited.</>}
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
      note="Intensity I = ε A B(T) per µm, the same source seen through the path at this range, and the band the detector actually uses. The signal is the integral of intensity × transmittance × response ÷ (R² · photon energy).">
      <LinePlot id="irst-int" x={s.lam_um} lines={inten} xLabel="Wavelength (µm)" yLabel="Intensity (W sr⁻¹ µm⁻¹)" logY themeKey={themeKey} height={190} />
      <LinePlot id="irst-tau" x={s.lam_um} lines={tr} xLabel="Wavelength (µm)" yLabel="Transmittance / response" yRange={[0, 1.02]} themeKey={themeKey} height={170} />
    </Panel>
  );
}

export { alpha };
