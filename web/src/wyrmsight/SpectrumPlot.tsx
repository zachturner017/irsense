// The lesson's explorable spectrum: blackbody curves from the engine (GET /api/wyrmsight/spectrum), a temperature
// the player can move, and a band they can shade. A text table under the plot gives the numbers. While exploring, the
// story bodies' exact peaks and band shares stay hidden (the steps ask the player to work them out), and the slider's
// 30 K steps skip 250, 305 and 1500 K for the same reason; "your body" shows everything.
//
// UX item 3: by default each curve is shown as a share of its own peak (relative glow) on a linear 0-25 µm axis with
// plain-number ticks, so the curves sit side by side and their peaks can be compared; "true brightness" switches to
// the engine's radiance on a log scale. A readout line works by mouse, touch and the arrow keys. Peak dots with
// labels appear only once the peak step is done (``peaks``).
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import uPlot from "uplot";
import { alpha, series, theme } from "../format";
import { axis, Chart, vline } from "../plots/Chart";
import { fetchSpectrum, type Spectrum } from "./api";

const NAMES: Record<number, string> = { 305: "copper drake", 320: "drake on the wing", 1500: "forge", 250: "cold stone" };
const nameOf = (t: number) => NAMES[t] ?? "your body";

export function useDark(): string {
  const mq = useMemo(() => matchMedia("(prefers-color-scheme: dark)"), []);
  const [dark, setDark] = useState(mq.matches);
  useEffect(() => {
    const f = () => setDark(mq.matches);
    mq.addEventListener("change", f);
    return () => mq.removeEventListener("change", f);
  }, [mq]);
  return dark ? "dark" : "light";
}

/** Line styles that pair with the colours, so the curves differ without colour too. */
export const DASHES: number[][] = [[], [9, 4], [2, 3], [12, 3, 2, 3]];
const X_MAX = 25;

/** A tick or readout number written out in full (no 1e3 notation). */
export function plain(v: number): string {
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (a >= 1) return Number(v.toPrecision(3)).toLocaleString("en-US", { maximumFractionDigits: 2 });
  const d = Math.min(12, Math.ceil(-Math.log10(a)) + 1);
  return Number(v.toFixed(d)).toFixed(d).replace(/0+$/, "").replace(/\.$/, "");
}

/** What a learner has tried on the plot (0.1's "Try it" list): added a body, turned on true brightness, shaded a band. */
export type ExploreEvent = "body" | "true" | "band";

export function SpectrumPlot({ temperatures, explore = true, initialBand = null, id, table = true, peak = true, peaks = false, onExplore }: {
  temperatures: number[]; explore?: boolean; initialBand?: [number, number] | null; id: string;
  /** the peak and share table; off where no peak is asked (UX item 1) */
  table?: boolean; peak?: boolean;
  /** labelled peak dots: only once the peak step is done (UX item 3) */
  peaks?: boolean;
  onExplore?: (e: ExploreEvent) => void;
}) {
  const themeKey = useDark();
  const [extra, setExtra] = useState(620);
  const [showExtra, setShowExtra] = useState(false);
  const [bandOn, setBandOn] = useState(initialBand !== null);
  const [band, setBand] = useState<[number, number]>(initialBand ?? [8, 12]);
  const [spec, setSpec] = useState<Spectrum | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [trueScale, setTrueScale] = useState(false);
  const [readX, setReadX] = useState<number | null>(null);
  const plot = useRef<uPlot | null>(null);
  const temps = useMemo(() => (showExtra ? [...temperatures, extra] : temperatures), [temperatures, showExtra, extra]);
  const bandValid = band[0] >= 0.5 && band[1] <= 40 && band[0] < band[1];

  useEffect(() => {
    let live = true;
    const h = setTimeout(() => {
      fetchSpectrum(temps, bandOn && bandValid ? band : null)
        .then((s) => { if (live) { setSpec(s); setErr(null); } })
        .catch((e: Error) => live && setErr(e.message));
    }, 120);
    return () => {
      live = false;
      clearTimeout(h);
    };
  }, [temps, bandOn, band, bandValid]);

  const xMax = Math.max(X_MAX, spec?.band ? Math.ceil(spec.band[1]) : 0);
  // relative glow: each curve divided by its own largest value on the grid
  const curves = useMemo(() => (spec?.curves ?? []).map((c) => {
    const top = Math.max(...c.radiance);
    return { ...c, shown: trueScale ? c.radiance : c.radiance.map((v) => v / top), top };
  }), [spec, trueScale]);
  const data = useMemo(() => (spec ? [spec.lam_um, ...curves.map((c) => c.shown)] as uPlot.AlignedData : null), [spec, curves]);
  const overlay = useMemo(() => ({ band: spec?.band ?? null, peaks: peaks ? curves.map((c) => [c.peak_um, trueScale ? c.top : 1]) : [], readX, trueScale }),
    [spec, curves, peaks, readX, trueScale]);
  const sig = `${id}|${themeKey}|${spec?.curves.length ?? 0}|${trueScale}|${xMax}`;
  const build = (w: number, h: number): uPlot.Options => {
    const t = theme();
    const grid = { stroke: alpha(t.grid.startsWith("#") ? t.grid : "#8c959f", 0.45), width: 1 };
    return {
      width: w,
      height: h,
      cursor: { drag: { x: false, y: false }, points: { size: 7 }, y: false },
      legend: { show: false },
      scales: {
        x: { time: false, range: () => [0, xMax] },
        y: trueScale ? { distr: 3, range: (_u, a, b) => [Math.max(a, b * 1e-6), b * 2] } : { range: () => [0, 1.08] },
      },
      axes: [
        axis(t, "Wavelength (µm)", { grid, splits: () => Array.from({ length: Math.floor(xMax / 5) + 1 }, (_, i) => i * 5),
          values: (_u, vs) => vs.map((v) => (v == null ? "" : plain(v))) }),
        trueScale
          ? axis(t, "True brightness (W m⁻² sr⁻¹ µm⁻¹)", { size: 78, grid,
            // a tick every tenfold, written out in full
            splits: (_u, _i, lo, hi) => {
              const out: number[] = [];
              for (let e = Math.ceil(Math.log10(lo) - 1e-9); e <= Math.log10(hi) + 1e-9; e += 1) out.push(10 ** e);
              return out;
            },
            filter: (_u, vs) => vs, values: (_u, vs) => vs.map((v) => (v == null ? "" : plain(v))) })
          : axis(t, "Relative glow (peak = 1)", { size: 48, grid, splits: () => [0, 0.25, 0.5, 0.75, 1],
            values: (_u, vs) => vs.map((v) => (v == null ? "" : plain(v))) }),
      ],
      series: [
        { label: "Wavelength" },
        ...curves.map((c, i) => ({ label: `${c.temperature_k} K ${nameOf(c.temperature_k)}`, stroke: series(i), width: 2,
          dash: DASHES[i % DASHES.length], points: { show: false } })),
      ],
      hooks: {
        setCursor: [(u) => {
          const l = u.cursor.left;
          if (l !== undefined && l >= 0) setReadX(u.posToVal(l, "x"));
        }],
        draw: [
          (u) => {
            const o = overlayRef.current;
            const b = o.band;
            if (b) {
              const x0 = u.valToPos(b[0], "x", true), x1 = u.valToPos(b[1], "x", true);
              u.ctx.save();
              u.ctx.fillStyle = alpha(series(5), 0.15);
              u.ctx.fillRect(x0, u.bbox.top, x1 - x0, u.bbox.height);
              u.ctx.restore();
            }
            if (o.readX !== null) vline(u, o.readX, t.ink2, [2, 2]);
            const dpr = devicePixelRatio;
            o.peaks.forEach(([px, py], i) => {
              const x = u.valToPos(px, "x", true), y = u.valToPos(py, "y", true);
              const ctx = u.ctx;
              ctx.save();
              ctx.fillStyle = series(i);
              ctx.beginPath();
              ctx.arc(x, y, 4.5 * dpr, 0, 2 * Math.PI);
              ctx.fill();
              const label = `peak ${px.toFixed(1)} µm`;
              ctx.font = `${12 * dpr}px ${t.font.replace(/^\d+px\s*/, "") || "sans-serif"}`;
              ctx.textAlign = "left";
              ctx.textBaseline = "alphabetic";
              const tw = ctx.measureText(label).width;
              const right = x + 8 * dpr + tw < u.bbox.left + u.bbox.width;
              const lx = right ? x + 8 * dpr : x - 8 * dpr - tw, ly = y + (16 + 16 * i) * dpr;
              ctx.fillStyle = alpha(t.surface.startsWith("#") ? t.surface : "#ffffff", 0.85);
              ctx.fillRect(lx - 2 * dpr, ly - 12 * dpr, tw + 4 * dpr, 16 * dpr);
              ctx.fillStyle = series(i);
              ctx.fillText(label, lx, ly);
              ctx.restore();
            });
          },
        ],
      },
    };
  };
  const overlayRef = useRef(overlay);
  overlayRef.current = overlay;

  // the readout: each body's glow at the wavelength under the cursor (nearest grid point)
  const readout = useMemo(() => {
    if (!spec || readX === null) return null;
    let k = 0;
    spec.lam_um.forEach((l, i) => { if (Math.abs(l - readX) < Math.abs(spec.lam_um[k] - readX)) k = i; });
    return { lam: spec.lam_um[k], vals: curves.map((c) => ({ name: nameOf(c.temperature_k), t: c.temperature_k, v: c.shown[k] })) };
  }, [spec, curves, readX]);
  const move = (x: number) => setReadX(Math.min(xMax, Math.max(spec?.lam_um[0] ?? 0.5, x)));
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? 1 : 0.1;
    const x = readX ?? 10;
    if (e.key === "ArrowRight" || e.key === "ArrowUp") move(x + step);
    else if (e.key === "ArrowLeft" || e.key === "ArrowDown") move(x - step);
    else if (e.key === "Home") move(0);
    else if (e.key === "End") move(xMax);
    else return;
    e.preventDefault();
  };
  const onPointer = (e: PointerEvent<HTMLDivElement>) => {
    // touch and pen (the mouse goes through uPlot's own cursor)
    const u = plot.current;
    if (!u || e.pointerType === "mouse") return;
    const r = u.over.getBoundingClientRect();
    if (e.clientX >= r.left && e.clientX <= r.right) move(u.posToVal(e.clientX - r.left, "x"));
  };
  const descId = `ws-spec-desc-${id}`;
  // while exploring, the story bodies' numbers are left for the learner to find; only a body of their own is filled in
  const tableNote = explore ? "The table below gives the numbers for a body you add; the story bodies are yours to work out."
    : "The table below gives the numbers.";

  return (
    <figure className="ws-spectrum" data-testid={`ws-spectrum-${id}`} data-peaks={overlay.peaks.length}>
      <ul className="ws-legend" aria-label="Curves">
        {curves.map((c, i) => (
          <li key={c.temperature_k}>
            <svg width="28" height="10" aria-hidden="true"><line x1="1" y1="5" x2="27" y2="5" stroke={series(i)} strokeWidth="2.5"
              strokeDasharray={DASHES[i % DASHES.length].join(" ") || undefined} /></svg>
            {c.temperature_k} K {nameOf(c.temperature_k)}
          </li>
        ))}
      </ul>
      <div className="ws-plot" tabIndex={0} role="group" onKeyDown={onKey} onPointerDown={onPointer} onPointerMove={onPointer}
        aria-label={`Spectrum plot. Use the left and right arrow keys to read the glow at each wavelength. ${table ? tableNote : ""}`}
        aria-describedby={descId} data-testid={`ws-plot-${id}`}>
        {data ? <Chart signature={sig} build={build} data={data} height={260} onChart={(u) => { plot.current = u; }}
          ariaLabel={trueScale ? "Blackbody glow per micron versus wavelength, log scale" : "Each body's glow as a share of its own peak, versus wavelength"}
          redrawKey={JSON.stringify(overlay)} /> : <p role="status">Drawing the spectrum…</p>}
      </div>
      <p className="ws-readout" id={descId} aria-live="polite" data-testid={`ws-readout-${id}`}>
        {readout ? <>At <strong>{readout.lam.toFixed(1)} µm</strong>: {readout.vals.map((v, i) => (
          <span key={v.t}>{i ? "; " : ""}{v.name} {trueScale ? plain(v.v) : v.v.toFixed(2)}</span>))}
          {trueScale ? " W m⁻² sr⁻¹ µm⁻¹" : " of its peak"}</>
          : "Move over the plot to read a wavelength and its glow (or focus it and use the arrow keys)."}
      </p>
      <label className="ws-scale">
        <input type="checkbox" checked={trueScale} onChange={(e) => { setTrueScale(e.target.checked); if (e.target.checked) onExplore?.("true"); }} data-testid={`ws-true-scale-${id}`} />
        {" "}Show true brightness (log scale)
      </label>
      <p className="ws-note">{trueScale
        ? "True brightness: how much each body really gives off per micron. Each gridline up is ten times more, so a hot body outshines a cool one at every wavelength."
        : curves.length === 1 ? "Relative glow: the curve is divided by its own peak, so it reaches 1."
          : "Relative glow: each curve is divided by its own peak, so every curve reaches 1 and you can compare where they peak."}
        {table ? ` ${tableNote}` : ""}</p>
      {err ? <p className="banner error" role="alert">{err}</p> : null}
      {explore ? (
        <div className="ws-spectrum-controls">
          <div className="ws-ctl-row" data-testid="ws-ctl-body">
          <label>
            <input type="checkbox" checked={showExtra} onChange={(e) => { setShowExtra(e.target.checked); if (e.target.checked) onExplore?.("body"); }} data-testid="ws-spec-extra-on" /> Add a body at
          </label>
          <input type="range" min={200} max={2000} step={30} value={extra} aria-label="Temperature of your body, kelvin"
            onChange={(e) => { setExtra(Number(e.target.value)); setShowExtra(true); onExplore?.("body"); }} data-testid="ws-spec-extra" />
          <output>{extra} K</output>
          </div>
          <div className="ws-ctl-row" data-testid="ws-ctl-band">
          <label>
            <input type="checkbox" checked={bandOn} onChange={(e) => { setBandOn(e.target.checked); if (e.target.checked) onExplore?.("band"); }} data-testid="ws-spec-band-on" /> Shade a band from
          </label>
          <input type="number" min={0.5} max={40} step={0.5} value={band[0]} aria-label="Band short edge, µm"
            onChange={(e) => { setBand([Number(e.target.value), band[1]]); setBandOn(true); onExplore?.("band"); }} className="ws-num" />
          <span>to</span>
          <input type="number" min={0.5} max={40} step={0.5} value={band[1]} aria-label="Band long edge, µm"
            onChange={(e) => { setBand([band[0], Number(e.target.value)]); setBandOn(true); onExplore?.("band"); }} className="ws-num" />
          <span>µm</span>
          </div>
          {bandOn && !bandValid ? <span className="ws-note" role="alert">The band must run from short to long, inside 0.5–40 µm.</span> : null}
        </div>
      ) : null}
      {spec && table && (peak || spec.band) ? (
        <table className="ws-table" data-testid={`ws-spectrum-table-${id}`}>
          <caption className="ws-note">Worked out exactly from the glow curve.</caption>
          <thead>
            <tr><th scope="col">Body</th>{peak ? <th scope="col">Peak</th> : null}{spec.band ? <th scope="col">Share in {spec.band[0]}–{spec.band[1]} µm</th> : null}</tr>
          </thead>
          <tbody>
            {spec.curves.map((c) => (
              <tr key={c.temperature_k}>
                <th scope="row">{c.temperature_k} K {nameOf(c.temperature_k)}</th>
                {peak ? <td>{explore && temperatures.includes(c.temperature_k) ? "read it off the plot" : `${c.peak_um.toFixed(2)} µm`}</td> : null}
                {spec.band ? <td>{c.band_share === undefined ? "" : explore && temperatures.includes(c.temperature_k) ? "work it out" : `${(c.band_share * 100).toFixed(2)} %`}</td> : null}
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </figure>
  );
}
