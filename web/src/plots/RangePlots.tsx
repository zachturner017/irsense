// Plot 1 (Pd and SNR vs range) and plot 6 (noise budget vs range).  Both share the range axis and a
// synchronised crosshair; clicking picks the range used by the single-range plots.
import { useMemo, useRef } from "react";
import uPlot from "uplot";
import type { Cfg, Ensemble, Payload, Result, Series } from "../api";
import { alpha, DASH, fmt, fmtKm, series, theme, toCsv } from "../format";
import { getPath } from "../schema";
import { axis, Chart, hline, vline } from "./Chart";
import { Panel } from "./Panel";

export const SYNC = "range";

export interface RangeProps {
  payload: Payload;
  pinned: Payload | null;
  pinName?: string;
  cfg: Cfg;
  detailRange: number;
  onPickRange: (km: number) => void;
  themeKey: string;
  ensemble?: Ensemble | null;
}

/** The ensemble, if it was computed on exactly this result's ranges. */
function ensembleFor(res: Result, e: Ensemble | null | undefined): Ensemble | null {
  if (!e || e.range_km.length !== res.range_km.length) return null;
  return e.range_km.every((r, i) => Math.abs(r - res.range_km[i]) < 1e-9 * r) ? e : null;
}

function effSnr(res: Result, cfg: Cfg): Series {
  const pol = getPath(cfg, "processing.detect_polarity");
  return res.data.snr.map((s) => {
    if (s === null) return null;
    const e = pol === "both" ? Math.abs(s) : pol === "hot" ? s : -s;
    return e > 0 ? e : null;
  });
}

/** Join the current and pinned tables on range (union of x, gaps where a table has no sample). */
function joined(cur: Result, curYs: Series[], pin: Result | null, pinYs: Series[]): uPlot.AlignedData {
  const a = [cur.range_km, ...curYs] as uPlot.AlignedData;
  if (!pin) return a;
  const b = [pin.range_km, ...pinYs] as uPlot.AlignedData;
  return uPlot.join([a, b]);
}

function clickToRange(u: uPlot, onPick: (km: number) => void) {
  let down: [number, number] | null = null;
  u.over.addEventListener("mousedown", (e) => (down = [e.clientX, e.clientY]));
  u.over.addEventListener("mouseup", (e) => {
    if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 4 && u.cursor.left !== undefined && u.cursor.left >= 0) {
      const x = u.posToVal(u.cursor.left, "x");
      if (Number.isFinite(x) && x > 0) onPick(+x.toPrecision(4));
    }
    down = null;
  });
}

const common = (_logX: boolean): Partial<uPlot.Options> => ({
  cursor: { sync: { key: SYNC, setSeries: false }, drag: { x: false, y: false }, points: { size: 8 } },
  legend: { live: true },
});

/** x scale fitted to the data (uPlot's log scales otherwise snap out to whole decades). */
const xScale = (logX: boolean): uPlot.Scale => ({ time: false, distr: logX ? 3 : 1, range: (_u, min, max) => [min, max] });

/** 1-2-5 style ticks for a log axis. */
export function logSplits(min: number, max: number): number[] {
  const out: number[] = [];
  const mant = max / min > 30 ? [1, 2, 5] : [1, 1.5, 2, 3, 5, 7];
  for (let e = Math.floor(Math.log10(min)) - 1; e <= Math.ceil(Math.log10(max)); e++)
    for (const m of mant) {
      const v = +(m * 10 ** e).toPrecision(3);
      if (v >= min * 0.999 && v <= max * 1.001) out.push(v);
    }
  return out;
}

const xAxisExtra = (logX: boolean): Partial<uPlot.Axis> =>
  logX ? { splits: (_u, _i, min, max) => logSplits(min, max), filter: (_u, splits) => splits, values: (_u, vs) => vs.map((v) => fmt(v, 3)) } : {};

export function PdPlot({ payload, pinned, pinName = "pinned", cfg, detailRange, onPickRange, themeKey, ensemble }: RangeProps) {
  const res = payload.result;
  const ens = ensembleFor(res, ensemble);
  const pin = pinned?.result ?? null;
  const k = res.meta.threshold_sigma;
  const logX = getPath(cfg, "platform.ranges.log") === true;
  const st = useRef({ res, pin, detailRange, k });
  st.current = { res, pin, detailRange, k };
  const pick = useRef(onPickRange);
  pick.current = onPickRange;

  const pdData = useMemo(() => joined(res, ens ? [res.data.pd, ens.pd_max, ens.pd_min] : [res.data.pd], pin, pin ? [pin.data.pd] : []), [res, pin, ens]);
  const snrData = useMemo(() => joined(res, [effSnr(res, cfg)], pin, pin ? [effSnr(pin, cfg)] : []), [res, pin, cfg]);
  const sig = `${themeKey}|${logX}|${!!pin}|${pinName}`;
  const pdSig = `${sig}|${ens ? ens.n : 0}`;

  const markers = (u: uPlot) => {
    const t = theme();
    const { res: r, pin: p, detailRange: R } = st.current;
    const h = r.headline;
    vline(u, R, t.ink2, [2, 3], u.series[1].label === "Pd" ? `detail ${fmt(R, 3)} km` : undefined, 14);
    if (h.range_pd90.status === "within") vline(u, h.range_pd90.value_km!, series(0), [], u.series[1].label === "Pd" ? `Pd 0.9: ${fmtKm(h.range_pd90.value_km)}` : undefined);
    if (h.range_pd50.status === "within") vline(u, h.range_pd50.value_km!, series(0), [6, 4], u.series[1].label === "Pd" ? `Pd 0.5: ${fmtKm(h.range_pd50.value_km)}` : undefined, 28);
    if (p && u.series[1].label === "Pd") {
      if (p.headline.range_pd90.status === "within") vline(u, p.headline.range_pd90.value_km!, series(1), [], undefined);
    }
  };

  const buildPd = (w: number, h: number): uPlot.Options => {
    const t = theme();
    return {
      ...common(logX),
      width: w,
      height: h,
      scales: { x: xScale(logX), y: { range: [0, 1.02] } },
      axes: [axis(t, "", { size: 30, ...xAxisExtra(logX) }), axis(t, "Probability of detection")],
      series: [
        { label: "Slant range (km)", value: (_u, v) => fmt(v, 4) },
        { label: "Pd", stroke: series(0), width: 2, value: (_u, v) => fmt(v, 3) },
        ...(ens
          ? [
              { label: `ensemble max (${ens.n})`, stroke: alpha(series(0), 0.45), width: 1, value: (_u: uPlot, v: number) => fmt(v, 3) },
              { label: "ensemble min", stroke: alpha(series(0), 0.45), width: 1, value: (_u: uPlot, v: number) => fmt(v, 3) },
            ]
          : []),
        ...(pin ? [{ label: `Pd (${pinName})`, stroke: series(1), width: 2, dash: DASH[1], value: (_u: uPlot, v: number) => fmt(v, 3) }] : []),
      ],
      bands: ens ? [{ series: [2, 3], fill: alpha(series(0), 0.16) }] : [],
      hooks: {
        init: [(u) => clickToRange(u, (km) => pick.current(km))],
        draw: [
          (u) => {
            hline(u, 0.9, "y", t.axis, [4, 4]);
            hline(u, 0.5, "y", t.axis, [4, 4]);
            markers(u);
          },
        ],
      },
    };
  };

  const buildSnr = (w: number, h: number): uPlot.Options => {
    const t = theme();
    return {
      ...common(logX),
      width: w,
      height: h,
      scales: { x: xScale(logX), y: { distr: 3 } },
      axes: [axis(t, "Slant range (km)", xAxisExtra(logX)), axis(t, "Peak-pixel SNR (|ΔN|/σ)")],
      series: [
        { label: "Slant range (km)", value: (_u, v) => fmt(v, 4) },
        { label: "SNR", stroke: series(0), width: 2, value: (_u, v) => fmt(v, 3) },
        ...(pin ? [{ label: `SNR (${pinName})`, stroke: series(1), width: 2, dash: DASH[1], value: (_u: uPlot, v: number) => fmt(v, 3) }] : []),
      ],
      hooks: {
        init: [(u) => clickToRange(u, (km) => pick.current(km))],
        draw: [
          (u) => {
            hline(u, st.current.k, "y", t.ink, [6, 4], `threshold ${fmt(st.current.k, 3)} σ (Pd = 0.5 here)`);
            markers(u);
          },
        ],
      },
    };
  };

  const h = res.headline;
  const csv = () =>
    toCsv(
      ["range_km", "pd", "snr", "snr_effective", "threshold_sigma", ...(ens ? ["pd_ensemble_min", "pd_ensemble_median", "pd_ensemble_max"] : [])],
      res.range_km.map((r, i) => [r, res.data.pd[i], res.data.snr[i], effSnr(res, cfg)[i], k, ...(ens ? [ens.pd_min[i], ens.pd_median[i], ens.pd_max[i]] : [])]),
    );
  return (
    <Panel
      id="pd"
      title="1 · Detection probability and SNR vs range"
      csv={csv}
      note={
        <>
          Pd = Q(k − SNR) with threshold k = {fmt(k, 3)} σ for the per-pixel false-alarm rate; Pd = 0.5 where SNR crosses the threshold. Pd 0.9:{" "}
          <b data-testid="pd90">{crossingText(h.range_pd90, res)}</b> · Pd 0.5: <b data-testid="pd50">{crossingText(h.range_pd50, res)}</b>. Click a range to inspect it below.
          {ens && (
            <span data-testid="ensemble-note">
              {" "}
              Shaded: Pd range over {ens.n} members varying the background (±{fmt(ens.spans.dT_k, 2)} K) and target (±{fmt(ens.spans.dT_tg_k ?? ens.spans.dT_k, 2)} K, one offset for the whole box) temperatures, emissivity (±{fmt(ens.spans.d_eps, 2)}),
              visibility (×/÷{fmt(ens.spans.vis_factor, 2)}) and path Cn² (×/÷{fmt(ens.spans.cn2_factor, 2)}); a sensitivity band, not a confidence interval.
            </span>
          )}
        </>
      }
    >
      <Chart signature={`pd|${pdSig}`} build={buildPd} data={pdData} height={190} ariaLabel="Probability of detection versus slant range" redrawKey={detailRange} />
      <Chart signature={`snr|${sig}`} build={buildSnr} data={snrData} height={210} ariaLabel="Signal-to-noise ratio versus slant range" redrawKey={detailRange} />
    </Panel>
  );
}

export function crossingText(c: Result["headline"]["range_pd90"], res: Result): string {
  if (c.status === "within") return fmtKm(c.value_km);
  if (c.status === "beyond") return `beyond ${fmtKm(c.value_km)} (end of sweep)`;
  const first = res.range_km.find((_, i) => res.data.pd[i] !== null);
  return `not reached (below ${fmt(c.level, 2)} at ${fmtKm(first ?? null)})`;
}

// ------------------------------------------------------------------------------------- plot 6
const NOISE: [string, string][] = [
  ["sigma_shot", "background shot"],
  ["sigma_dark", "dark-current shot"],
  ["sigma_read", "read noise"],
  ["sigma_quant", "quantisation"],
  ["sigma_fpn", "residual FPN"],
  ["sigma_clutter", "structured clutter"],
];

export function dominantSegments(res: Result): { from: number; to: number; term: string }[] {
  const segs: { from: number; to: number; term: string }[] = [];
  res.range_km.forEach((r, i) => {
    let best = -1,
      term = "";
    for (const [k, name] of NOISE) {
      const v = res.data[k]?.[i];
      if (v !== null && v !== undefined && v > best) {
        best = v;
        term = name;
      }
    }
    if (!term) return;
    const last = segs[segs.length - 1];
    if (last && last.term === term) last.to = r;
    else segs.push({ from: r, to: r, term });
  });
  return segs;
}

export function NoisePlot({ payload, pinned, pinName = "pinned", cfg, detailRange, onPickRange, themeKey }: RangeProps) {
  const res = payload.result;
  const pin = pinned?.result ?? null;
  const logX = getPath(cfg, "platform.ranges.log") === true;
  const segs = useMemo(() => dominantSegments(res), [res]);
  const st = useRef({ segs, detailRange });
  st.current = { segs, detailRange };
  const pick = useRef(onPickRange);
  pick.current = onPickRange;
  const pos = (s: Series) => s.map((v) => (v !== null && v > 0 ? v : null));
  const absS = (s: Series) => s.map((v) => (v !== null && v !== 0 ? Math.abs(v) : null));
  const data = useMemo(
    () =>
      joined(
        res,
        [...NOISE.map(([k]) => pos(res.data[k] ?? [])), pos(res.data.sigma), absS(res.data.dN)],
        pin,
        pin ? [pos(pin.data.sigma)] : [],
      ),
    [res, pin],
  );
  const build = (w: number, h: number): uPlot.Options => {
    const t = theme();
    return {
      ...common(logX),
      width: w,
      height: h,
      scales: { x: xScale(logX), y: { distr: 3 } },
      axes: [axis(t, "Slant range (km)", xAxisExtra(logX)), axis(t, "Electrons rms (peak pixel)", { size: 72 })],
      series: [
        { label: "Slant range (km)", value: (_u, v) => fmt(v, 4) },
        ...NOISE.map(([, name], i) => ({ label: name, stroke: series(i), width: 1.5, dash: DASH[i % DASH.length], points: { show: false }, value: (_u: uPlot, v: number) => fmt(v, 3) })),
        { label: "total noise σ", stroke: t.ink, width: 2.5, points: { show: false }, value: (_u: uPlot, v: number) => fmt(v, 3) },
        { label: "signal |ΔN|", stroke: t.ink2, width: 1.5, dash: [8, 3, 2, 3], points: { show: false }, value: (_u: uPlot, v: number) => fmt(v, 3) },
        ...(pin ? [{ label: `total σ (${pinName})`, stroke: series(5), width: 2, dash: DASH[1], points: { show: false }, value: (_u: uPlot, v: number) => fmt(v, 3) }] : []),
      ],
      hooks: {
        init: [(u) => clickToRange(u, (km) => pick.current(km))],
        drawClear: [
          (u) => {
            // shade alternate dominant-term regions
            const ctx = u.ctx;
            const { top, height } = u.bbox;
            st.current.segs.forEach((s, i) => {
              if (i % 2 === 0) return;
              const x0 = u.valToPos(s.from, "x", true),
                x1 = u.valToPos(s.to, "x", true);
              ctx.fillStyle = t.grid;
              ctx.fillRect(x0, top, Math.max(1, x1 - x0), height);
            });
          },
        ],
        draw: [
          (u) => {
            vline(u, st.current.detailRange, t.ink2, [2, 3]);
            const ctx = u.ctx;
            ctx.save();
            ctx.fillStyle = t.ink;
            ctx.font = `${11 * devicePixelRatio}px ${getComputedStyle(document.documentElement).getPropertyValue("--font")}`;
            ctx.textAlign = "center";
            for (const s of st.current.segs) {
              const x0 = u.valToPos(s.from, "x", true),
                x1 = u.valToPos(s.to, "x", true);
              const label = `${s.term} limited`;
              if (x1 - x0 > ctx.measureText(label).width + 6) ctx.fillText(label, (x0 + x1) / 2, u.bbox.top + 14 * devicePixelRatio);
            }
            ctx.restore();
          },
        ],
      },
    };
  };
  const csv = () =>
    toCsv(
      ["range_km", ...NOISE.map(([k]) => `${k}_e`), "sigma_total_e", "dN_e", "dominant"],
      res.range_km.map((r, i) => [r, ...NOISE.map(([k]) => res.data[k]?.[i] ?? null), res.data.sigma[i], res.data.dN[i], segs.find((s) => r >= s.from && r <= s.to)?.term ?? ""]),
    );
  return (
    <Panel
      id="noise"
      title="6 · Noise budget vs range"
      csv={csv}
      note={
        <>
          Noise terms in the peak pixel, added in quadrature to the total. Structured clutter (when on) is static: averaging frames or collecting more light does not reduce it. Dominant regime:{" "}
          <b data-testid="dominant">{segs.map((s) => `${s.term} (${fmt(s.from, 3)}–${fmt(s.to, 3)} km)`).join(", ") || "–"}</b>.
        </>
      }
    >
      <Chart signature={`noise|${themeKey}|${logX}|${!!pin}|${pinName}`} build={build} data={data} height={260} ariaLabel="Noise terms versus slant range" redrawKey={detailRange} />
    </Panel>
  );
}
