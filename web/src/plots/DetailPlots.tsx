// Plots 3 (spectra with draggable band edges), 4 (contrast vs local time), 5 (MTF budget and
// ensquared energy) and 7 (synthetic image).
import { useEffect, useMemo, useRef } from "react";
import uPlot from "uplot";
import type { Detail, Diurnal, Payload } from "../api";
import { DASH, fmt, series, theme, toCsv } from "../format";
import { axis, Chart, hline, vline } from "./Chart";
import { Panel } from "./Panel";

const nul = (a: (number | null)[]) => a.map((v) => (v !== null && Number.isFinite(v) ? v : null));

// ------------------------------------------------------------------------------------- plot 3
export interface SpectraProps {
  detail: Detail | undefined;
  band: [number, number];
  limits: [number, number];
  onBand: (edge: 0 | 1, um: number) => void;
  themeKey: string;
}

function attachEdgeDrag(u: uPlot, getBand: () => [number, number], onBand: (edge: 0 | 1, um: number) => void, limits: () => [number, number]) {
  let active: 0 | 1 | null = null;
  const near = (clientX: number): 0 | 1 | null => {
    const r = u.over.getBoundingClientRect();
    const x = clientX - r.left;
    const b = getBand();
    const d = b.map((v) => Math.abs(u.valToPos(v, "x") - x));
    const i = d[0] <= d[1] ? 0 : 1;
    return d[i] <= 8 ? (i as 0 | 1) : null;
  };
  u.over.addEventListener("mousemove", (e) => {
    if (active === null) u.over.style.cursor = near(e.clientX) !== null ? "ew-resize" : "";
  });
  u.over.addEventListener("mousedown", (e) => {
    active = near(e.clientX);
    if (active === null) return;
    e.preventDefault();
    e.stopPropagation();
    const move = (ev: MouseEvent) => {
      const r = u.over.getBoundingClientRect();
      const [lo, hi] = limits();
      const b = getBand();
      let v = +u.posToVal(ev.clientX - r.left, "x").toFixed(2);
      v = Math.min(hi, Math.max(lo, v));
      if (active === 0) v = Math.min(v, b[1] - 0.1);
      else v = Math.max(v, b[0] + 0.1);
      if (v !== b[active!]) onBand(active!, +v.toFixed(2));
    };
    const up = () => {
      active = null;
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  });
}

export function SpectraPlot({ detail, band, limits, onBand, themeKey }: SpectraProps) {
  const s = detail?.spectra;
  const bandRef = useRef(band);
  bandRef.current = band;
  const cb = useRef(onBand);
  cb.current = onBand;
  const lim = useRef(limits);
  lim.current = limits;
  const faces = s?.target_faces ?? [];
  const faceSig = faces.map((f) => `${f.name}:${f.weight.toFixed(3)}`).join(",");
  const radData = useMemo<uPlot.AlignedData>(
    () =>
      s
        ? [s.lambda_um, s.target_W_m2_sr_um, s.background_W_m2_sr_um, s.apparent_target_W_m2_sr_um, s.apparent_background_W_m2_sr_um, s.path_W_m2_sr_um, ...faces.map((f) => f.W_m2_sr_um)]
        : [[], [], [], [], [], []],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [s],
  );
  const relData = useMemo<uPlot.AlignedData>(() => {
    if (!s) return [[], [], []];
    const m = Math.max(...s.response) || 1;
    return [s.lambda_um, s.transmittance, s.response.map((v) => v / m)];
  }, [s]);
  const edges = (u: uPlot) => {
    const t = theme();
    const [a, b] = bandRef.current;
    const { top, height } = u.bbox;
    const x0 = u.valToPos(a, "x", true),
      x1 = u.valToPos(b, "x", true);
    u.ctx.save();
    u.ctx.fillStyle = t.grid;
    u.ctx.globalAlpha = 0.5;
    u.ctx.fillRect(x0, top, x1 - x0, height);
    u.ctx.restore();
    for (const x of [a, b]) vline(u, x, t.ink, [], undefined);
    // drag handles
    for (const x of [x0, x1]) {
      u.ctx.save();
      u.ctx.fillStyle = t.ink;
      u.ctx.fillRect(x - 3 * devicePixelRatio, top + height / 2 - 10 * devicePixelRatio, 6 * devicePixelRatio, 20 * devicePixelRatio);
      u.ctx.restore();
    }
  };
  const base = (w: number, h: number, ylabel: string, yscale: uPlot.Scale, xlabel: string): Pick<uPlot.Options, "width" | "height" | "scales" | "axes" | "cursor" | "legend"> => {
    const t = theme();
    return {
      width: w,
      height: h,
      cursor: { sync: { key: "lambda" }, drag: { x: false, y: false } },
      legend: { live: true },
      scales: { x: { time: false }, y: yscale },
      axes: [axis(t, xlabel, xlabel ? {} : { size: 30 }), axis(t, ylabel, { size: 56 })],
    };
  };
  const buildRad = (w: number, h: number): uPlot.Options => ({
    ...base(w, h, "Radiance (W m⁻² sr⁻¹ µm⁻¹)", {}, ""),
    series: [
      { label: "λ (µm)", value: (_u, v) => fmt(v, 4) },
      { label: "target (surface)", stroke: series(0), width: 2, value: (_u, v) => fmt(v, 3) },
      { label: "background (surface)", stroke: series(1), width: 2, value: (_u, v) => fmt(v, 3) },
      { label: "target at aperture", stroke: series(0), width: 1.5, dash: DASH[1], value: (_u, v) => fmt(v, 3) },
      { label: "background at aperture", stroke: series(1), width: 1.5, dash: DASH[1], value: (_u, v) => fmt(v, 3) },
      { label: "path radiance", stroke: series(2), width: 1.5, dash: DASH[2], value: (_u, v) => fmt(v, 3) },
      ...faces.map((f, i) => ({ label: `target: ${f.name} (${fmt(100 * f.weight, 3)} %)`, stroke: series(3 + i), width: 1, dash: [2, 3], value: (_u: uPlot, v: number) => fmt(v, 3) })),
    ],
    hooks: { init: [(u) => attachEdgeDrag(u, () => bandRef.current, (e, v) => cb.current(e, v), () => lim.current)], drawClear: [edges] },
  });
  const buildRel = (w: number, h: number): uPlot.Options => ({
    ...base(w, h, "Fraction", { range: [0, 1.02] }, "Wavelength (µm)"),
    series: [
      { label: "λ (µm)", value: (_u, v) => fmt(v, 4) },
      { label: "path transmittance", stroke: series(0), width: 2, value: (_u, v) => fmt(v, 3) },
      { label: "system response (normalised)", stroke: series(1), width: 2, dash: DASH[1], value: (_u, v) => fmt(v, 3) },
    ],
    hooks: { init: [(u) => attachEdgeDrag(u, () => bandRef.current, (e, v) => cb.current(e, v), () => lim.current)], drawClear: [edges] },
  });
  const csv = () =>
    s
      ? toCsv(
          ["lambda_um", "target_W_m2_sr_um", "background_W_m2_sr_um", "apparent_target_W_m2_sr_um", "apparent_background_W_m2_sr_um", "path_W_m2_sr_um", "transmittance", "response"],
          s.lambda_um.map((l, i) => [l, s.target_W_m2_sr_um[i], s.background_W_m2_sr_um[i], s.apparent_target_W_m2_sr_um[i], s.apparent_background_W_m2_sr_um[i], s.path_W_m2_sr_um[i], s.transmittance[i], s.response[i]]),
        )
      : "";
  const bandKey = `${band[0]}-${band[1]}`;
  return (
    <Panel
      id="spectra"
      title={`3 · Spectra at ${detail ? fmt(detail.range_km, 3) : "–"} km`}
      csv={s ? csv : undefined}
      note={
        <>
          Surface-leaving and at-aperture radiance (dotted: each visible face's weighted contribution to the target radiance; they add up to the target curve); the shaded band is the cold filter (<b data-testid="band">{fmt(band[0], 3)}–{fmt(band[1], 3)} µm</b>). Drag either edge
          to move it.
        </>
      }
    >
      <Chart signature={`rad|${themeKey}|${faceSig}`} build={buildRad} data={radData} height={220} ariaLabel="Spectral radiance of target, background and path" redrawKey={bandKey} />
      <Chart signature={`rel|${themeKey}`} build={buildRel} data={relData} height={150} ariaLabel="Path transmittance and system spectral response" redrawKey={bandKey} />
    </Panel>
  );
}

// ------------------------------------------------------------------------------------- plot 4
export function DiurnalPlot({ diurnal, pinned, pinName = "pinned", onHour, themeKey }: { diurnal: Diurnal | undefined; pinned: Payload | null; pinName?: string; onHour: (h: number) => void; themeKey: string }) {
  const d = diurnal;
  const pd = pinned?.diurnal;
  const st = useRef(d);
  st.current = d;
  const cb = useRef(onHour);
  cb.current = onHour;
  const tData = useMemo<uPlot.AlignedData>(() => (d ? [d.hours, d.T_bg_K.map((v) => v - 273.15), d.T_tg_K.map((v) => v - 273.15), d.T_air_K.map((v) => v - 273.15)] : [[], [], [], []]), [d]);
  const dData = useMemo<uPlot.AlignedData>(() => (d ? [d.hours, d.dT_K, ...(pd ? [pd.dT_K] : [])] : [[], []]), [d, pd]);
  const night = (u: uPlot) => {
    const dd = st.current;
    if (!dd) return;
    const t = theme();
    const { top, height } = u.bbox;
    u.ctx.save();
    u.ctx.fillStyle = t.grid;
    for (let i = 0; i < dd.hours.length - 1; i++) {
      if (dd.sun_el_deg[i] < 0) {
        const x0 = u.valToPos(dd.hours[i], "x", true),
          x1 = u.valToPos(dd.hours[i + 1], "x", true);
        u.ctx.fillRect(x0, top, x1 - x0 + 0.5, height);
      }
    }
    u.ctx.restore();
  };
  const marks = (u: uPlot, labels: boolean) => {
    const dd = st.current;
    if (!dd) return;
    const t = theme();
    vline(u, dd.hour, t.ink, [], labels ? `now ${hhmm(dd.hour)}` : undefined);
    dd.crossover_hours.forEach((h, i) => vline(u, h, series(3), [6, 4], labels ? `crossover ${hhmm(h)}` : undefined, 14 * (i + 1)));
  };
  const click = (u: uPlot) => {
    let down: number | null = null;
    u.over.addEventListener("mousedown", (e) => (down = e.clientX));
    u.over.addEventListener("mouseup", (e) => {
      if (down !== null && Math.abs(e.clientX - down) < 4 && u.cursor.left !== undefined && u.cursor.left >= 0) {
        const h = Math.round(u.posToVal(u.cursor.left, "x") * 4) / 4;
        if (h >= 0 && h <= 24) cb.current(h);
      }
      down = null;
    });
  };
  const opts = (w: number, h: number, ylabel: string, xlabel: string): Pick<uPlot.Options, "width" | "height" | "scales" | "axes" | "cursor" | "legend"> => {
    const t = theme();
    return {
      width: w,
      height: h,
      cursor: { sync: { key: "hour" }, drag: { x: false, y: false } },
      legend: { live: true },
      scales: { x: { time: false, range: [0, 24] } },
      axes: [axis(t, xlabel, { values: (_u, vs) => vs.map((v) => `${v}h`), incrs: [1, 2, 3, 6], ...(xlabel ? {} : { size: 30 }) }), axis(t, ylabel, { size: 48 })],
    };
  };
  const buildT = (w: number, h: number): uPlot.Options => ({
    ...opts(w, h, "Temperature (°C)", ""),
    series: [
      { label: "local hour", value: (_u, v) => hhmm(v) },
      { label: "background", stroke: series(1), width: 2, value: (_u, v) => fmt(v, 3) },
      { label: "target", stroke: series(0), width: 2, value: (_u, v) => fmt(v, 3) },
      { label: "air", stroke: series(2), width: 1.5, dash: DASH[2], value: (_u, v) => fmt(v, 3) },
    ],
    hooks: { init: [click], drawClear: [night], draw: [(u) => marks(u, false)] },
  });
  const buildD = (w: number, h: number): uPlot.Options => ({
    ...opts(w, h, "ΔT target − background (K)", "Local solar time (h)"),
    series: [
      { label: "local hour", value: (_u, v) => hhmm(v) },
      { label: "ΔT", stroke: series(0), width: 2, value: (_u, v) => fmt(v, 3) },
      ...(pd ? [{ label: `ΔT (${pinName})`, stroke: series(1), width: 2, dash: DASH[1], value: (_u: uPlot, v: number) => fmt(v, 3) }] : []),
    ],
    hooks: {
      init: [click],
      drawClear: [night],
      draw: [
        (u) => {
          hline(u, 0, "y", theme().ink2, [2, 2]);
          marks(u, true);
        },
      ],
    },
  });
  const csv = () => (d ? toCsv(["hour", "T_bg_K", "T_tg_K", "T_air_K", "dT_K", "sun_el_deg"], d.hours.map((h, i) => [h, d.T_bg_K[i], d.T_tg_K[i], d.T_air_K[i], d.dT_K[i], d.sun_el_deg[i]])) : "");
  return (
    <Panel
      id="diurnal"
      title="4 · Thermal contrast vs local time"
      csv={d ? csv : undefined}
      note={
        d ? (
          <>
            Temperature difference between target and background over a day (shaded: sun below the horizon). Thermal crossover, where the contrast changes sign:{" "}
            <b data-testid="crossover">{d.crossover_hours.length ? d.crossover_hours.map(hhmm).join(", ") : "none"}</b>
            {d.target_mode !== "thermal" && ` (target mode “${d.target_mode}”)`}. Click to set the time of day.
          </>
        ) : (
          "Waiting for a result…"
        )
      }
    >
      <Chart signature={`dT|${themeKey}`} build={buildT} data={tData} height={170} ariaLabel="Target, background and air temperature over a day" redrawKey={d?.hour} />
      <Chart signature={`dd|${themeKey}|${!!pd}|${pinName}`} build={buildD} data={dData} height={170} ariaLabel="Target minus background temperature over a day" redrawKey={d?.hour} />
    </Panel>
  );
}

export function hhmm(h: number): string {
  const m = Math.round(h * 60);
  return `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

// ------------------------------------------------------------------------------------- plot 5
const MTF_KEYS: [string, string][] = [
  ["diffraction", "diffraction"],
  ["wavefront", "wavefront error"],
  ["turbulence", "turbulence"],
  ["jitter", "jitter"],
  ["smear", "smear"],
  ["pixel", "pixel aperture"],
];

export function MtfPlot({ detail, pinned, pinName = "pinned", themeKey }: { detail: Detail | undefined; pinned: Payload | null; pinName?: string; themeKey: string }) {
  const m = detail?.mtf;
  const e = detail?.ensquared;
  const pm = pinned?.detail?.mtf;
  const pe = pinned?.detail?.ensquared;
  const st = useRef({ m, e });
  st.current = { m, e };
  const mData = useMemo<uPlot.AlignedData>(() => {
    if (!m) return [[], ...MTF_KEYS.map(() => []), []];
    const a = [m.xi_cyc_mrad, ...MTF_KEYS.map(([k]) => nul(m.components[k])), nul(m.system)] as uPlot.AlignedData;
    return pm ? uPlot.join([a, [pm.xi_cyc_mrad, nul(pm.system)] as uPlot.AlignedData]) : a;
  }, [m, pm]);
  const eData = useMemo<uPlot.AlignedData>(() => {
    if (!e) return [[], []];
    const a = [e.width_px, e.fraction] as uPlot.AlignedData;
    return pe ? uPlot.join([a, [pe.width_px, pe.fraction] as uPlot.AlignedData]) : a;
  }, [e, pe]);
  const buildM = (w: number, h: number): uPlot.Options => {
    const t = theme();
    return {
      width: w,
      height: h,
      cursor: { drag: { x: false, y: false } },
      scales: { x: { time: false }, y: { range: [0, 1.02] } },
      axes: [axis(t, "Spatial frequency (cycles/mrad)"), axis(t, "MTF")],
      series: [
        { label: "ξ (cyc/mrad)", value: (_u, v) => fmt(v, 3) },
        ...MTF_KEYS.map(([, label], i) => ({ label, stroke: series(i), width: 1.5, dash: DASH[i % DASH.length], value: (_u: uPlot, v: number) => fmt(v, 3) })),
        { label: "system (polychromatic)", stroke: t.ink, width: 2.5, value: (_u: uPlot, v: number) => fmt(v, 3) },
        ...(pm ? [{ label: `system (${pinName})`, stroke: series(7), width: 2, dash: DASH[1], value: (_u: uPlot, v: number) => fmt(v, 3) }] : []),
      ],
      hooks: { draw: [(u) => st.current.m && vline(u, st.current.m.nyquist_cyc_mrad, t.ink2, [4, 4], `Nyquist ${fmt(st.current.m.nyquist_cyc_mrad, 3)}`)] },
    };
  };
  const buildE = (w: number, h: number): uPlot.Options => {
    const t = theme();
    return {
      width: w,
      height: h,
      cursor: { drag: { x: false, y: false } },
      scales: { x: { time: false, range: [0, 6] }, y: { range: [0, 1.02] } },
      axes: [axis(t, "Square width (pixels)"), axis(t, "Ensquared energy")],
      series: [
        { label: "width (px)", value: (_u, v) => fmt(v, 3) },
        { label: "ensquared energy", stroke: series(0), width: 2, value: (_u, v) => fmt(v, 3) },
        ...(pe ? [{ label: pinName, stroke: series(1), width: 2, dash: DASH[1], value: (_u: uPlot, v: number) => fmt(v, 3) }] : []),
      ],
      hooks: { draw: [(u) => st.current.e && vline(u, 1, t.ink2, [4, 4], `1 px: ${fmt(st.current.e.in_one_pixel, 3)}`)] },
    };
  };
  const csv = () =>
    m
      ? toCsv(
          ["xi_cyc_mrad", ...MTF_KEYS.map(([k]) => k), "system"],
          m.xi_cyc_mrad.map((x, i) => [x, ...MTF_KEYS.map(([k]) => m.components[k][i]), m.system[i]]),
        )
      : "";
  return (
    <Panel
      id="mtf"
      title="5 · MTF budget and ensquared energy"
      csv={m ? csv : undefined}
      note={
        m && e ? (
          <>
            Components at the band-centre wavelength {fmt(m.lambda_center_um, 3)} µm; the system curve is band-weighted. A point source puts{" "}
            <b data-testid="ee1">{fmt(100 * e.in_one_pixel, 3)} %</b> of its energy in one pixel-sized square.
          </>
        ) : (
          "Waiting for a result…"
        )
      }
    >
      <Chart signature={`mtf|${themeKey}|${!!pm}|${pinName}`} build={buildM} data={mData} height={230} ariaLabel="Modulation transfer function components" />
      <Chart signature={`ee|${themeKey}|${!!pe}|${pinName}`} build={buildE} data={eData} height={160} ariaLabel="Ensquared energy versus square width" />
    </Panel>
  );
}

// ------------------------------------------------------------------------------------- plot 7
export function ImagePlot({ detail, seed, onSeed }: { detail: Detail | undefined; seed: number; onSeed: (s: number) => void }) {
  const im = detail?.image;
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current;
    if (!c || !im) return;
    const [h, w] = im.shape;
    c.width = w;
    c.height = h;
    const flat = im.pixels.flat();
    const sorted = [...flat].sort((a, b) => a - b);
    const lo = sorted[Math.floor(0.005 * (sorted.length - 1))];
    const hi = sorted[Math.ceil(0.995 * (sorted.length - 1))];
    const span = hi - lo || 1;
    const ctx = c.getContext("2d")!;
    const img = ctx.createImageData(w, h);
    for (let i = 0; i < flat.length; i++) {
      const g = Math.max(0, Math.min(255, Math.round((255 * (flat[i] - lo)) / span)));
      img.data[4 * i] = img.data[4 * i + 1] = img.data[4 * i + 2] = g;
      img.data[4 * i + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
  }, [im]);
  const csv = () => (im ? im.pixels.map((r) => r.join(",")).join("\n") + "\n" : "");
  return (
    <Panel
      id="image"
      title={`7 · Synthetic image at ${im ? fmt(im.range_km, 3) : "–"} km`}
      csv={im ? csv : undefined}
      note={
        im ? (
          <>
            One frame{im.t_int_ms !== undefined ? ` (${fmt(im.t_int_ms, 3)} ms)` : ""}, contrast-stretched 0.5–99.5 %: shot, read, fixed-pattern and quantisation noise on the blurred
            target. Target covers {fmt(im.pix, 3)} px; peak-pixel SNR <b data-testid="image-snr">{fmt(im.snr, 3)}</b>; background {fmt(im.background, 3)} {im.unit}, σ {fmt(im.sigma, 3)} {im.unit}.
          </>
        ) : (
          "Waiting for a result…"
        )
      }
      footer={
        <div className="seed">
          <label>
            Noise seed{" "}
            <input
              type="number"
              min={0}
              step={1}
              value={seed}
              aria-label="Noise seed"
              onChange={(e) => {
                const n = Math.trunc(Number(e.currentTarget.value));
                if (Number.isFinite(n) && n >= 0 && n < 2 ** 31) onSeed(n);
              }}
            />
          </label>
          <button type="button" className="small" onClick={() => onSeed(seed + 1)}>
            New noise
          </button>
        </div>
      }
    >
      {im ? <canvas ref={ref} className="export pixelated image" aria-label="Synthetic sensor image" role="img" /> : <p className="empty">No image.</p>}
    </Panel>
  );
}
