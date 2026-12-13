// The lesson's explorable spectrum: blackbody curves from the engine (GET /api/wyrmsight/spectrum), a temperature
// the player can move, and a band they can shade. A text table under the plot gives the numbers. While exploring, the
// story bodies' exact peaks and band shares stay hidden (the steps ask the player to work them out), and the slider's
// 30 K steps skip 250, 305 and 1500 K for the same reason; "your body" shows everything.
import { useEffect, useMemo, useState } from "react";
import uPlot from "uplot";
import { alpha, fmt, series, theme } from "../format";
import { axis, Chart, vline } from "../plots/Chart";
import { fetchSpectrum, type Spectrum } from "./api";

const NAMES: Record<number, string> = { 305: "copper drake", 1500: "forge", 250: "cold stone" };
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

export function SpectrumPlot({ temperatures, explore = true, initialBand = null, id, table = true, peak = true }: {
  temperatures: number[]; explore?: boolean; initialBand?: [number, number] | null; id: string;
  /** the peak and share table; off where no peak is asked (UX item 1) */
  table?: boolean; peak?: boolean;
}) {
  const themeKey = useDark();
  const [extra, setExtra] = useState(620);
  const [showExtra, setShowExtra] = useState(false);
  const [bandOn, setBandOn] = useState(initialBand !== null);
  const [band, setBand] = useState<[number, number]>(initialBand ?? [8, 12]);
  const [spec, setSpec] = useState<Spectrum | null>(null);
  const [err, setErr] = useState<string | null>(null);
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

  const data = useMemo(() => (spec ? [spec.lam_um, ...spec.curves.map((c) => c.radiance)] as uPlot.AlignedData : null), [spec]);
  const overlay = useMemo(() => ({ band: spec?.band ?? null, peaks: spec?.curves.map((c) => c.peak_um) ?? [] }), [spec]);
  const sig = `${id}|${themeKey}|${spec?.curves.length ?? 0}`;
  const build = (w: number, h: number): uPlot.Options => {
    const t = theme();
    return {
      width: w,
      height: h,
      cursor: { drag: { x: false, y: false }, points: { size: 7 } },
      legend: { live: true },
      scales: { x: { time: false, distr: 3, range: () => [0.5, 40] }, y: { distr: 3, range: (_u, a, b) => [Math.max(a, b * 1e-6), b * 2] } },
      axes: [axis(t, "Wavelength (µm)"), axis(t, "Glow per µm (W m⁻² sr⁻¹ µm⁻¹)", { size: 70, values: (_u, vs) => vs.map((v) => (v == null ? "" : v.toExponential(0).replace("e+", "e"))) })],
      series: [
        { label: "Wavelength", value: (_u, v) => `${fmt(v, 3)} µm` },
        ...(spec?.curves ?? []).map((c, i) => ({ label: `${c.temperature_k} K ${nameOf(c.temperature_k)}`, stroke: series(i), width: 2, value: (_u: uPlot, v: number | null) => fmt(v, 3) })),
      ],
      hooks: {
        draw: [
          (u) => {
            const b = overlay.band;
            if (b) {
              const x0 = u.valToPos(b[0], "x", true), x1 = u.valToPos(b[1], "x", true);
              u.ctx.save();
              u.ctx.fillStyle = alpha(series(5), 0.15);
              u.ctx.fillRect(x0, u.bbox.top, x1 - x0, u.bbox.height);
              u.ctx.restore();
            }
            overlay.peaks.forEach((p, i) => vline(u, p, series(i), [3, 3]));
          },
        ],
      },
    };
  };

  return (
    <figure className="ws-spectrum" data-testid={`ws-spectrum-${id}`}>
      {data ? <Chart signature={sig} build={build} data={data} height={260} ariaLabel="Blackbody glow per micron versus wavelength; the table below gives the numbers" redrawKey={JSON.stringify(overlay)} /> : <p role="status">Drawing the spectrum…</p>}
      {err ? <p className="banner error" role="alert">{err}</p> : null}
      {explore ? (
        <div className="ws-spectrum-controls">
          <label>
            <input type="checkbox" checked={showExtra} onChange={(e) => setShowExtra(e.target.checked)} data-testid="ws-spec-extra-on" /> Add a body at
          </label>
          <input type="range" min={200} max={2000} step={30} value={extra} disabled={!showExtra} aria-label="Temperature of your body, kelvin"
            onChange={(e) => setExtra(Number(e.target.value))} data-testid="ws-spec-extra" />
          <output>{extra} K</output>
          <label>
            <input type="checkbox" checked={bandOn} onChange={(e) => setBandOn(e.target.checked)} data-testid="ws-spec-band-on" /> Shade a band from
          </label>
          <input type="number" min={0.5} max={40} step={0.5} value={band[0]} disabled={!bandOn} aria-label="Band short edge, µm"
            onChange={(e) => setBand([Number(e.target.value), band[1]])} className="ws-num" />
          <span>to</span>
          <input type="number" min={0.5} max={40} step={0.5} value={band[1]} disabled={!bandOn} aria-label="Band long edge, µm"
            onChange={(e) => setBand([band[0], Number(e.target.value)])} className="ws-num" />
          <span>µm</span>
          {bandOn && !bandValid ? <span className="ws-note" role="alert">The band must run from short to long, inside 0.5–40 µm.</span> : null}
        </div>
      ) : null}
      {spec && table && (peak || spec.band) ? (
        <table className="ws-table" data-testid={`ws-spectrum-table-${id}`}>
          <caption className="ws-note">Computed from the engine's Planck function.</caption>
          <thead>
            <tr><th scope="col">Body</th>{peak ? <th scope="col">Peak</th> : null}{spec.band ? <th scope="col">Share in {spec.band[0]}–{spec.band[1]} µm</th> : null}</tr>
          </thead>
          <tbody>
            {spec.curves.map((c) => (
              <tr key={c.temperature_k}>
                <th scope="row">{c.temperature_k} K {nameOf(c.temperature_k)}</th>
                {peak ? <td>{explore ? "read it off the plot" : `${c.peak_um.toFixed(2)} µm`}</td> : null}
                {spec.band ? <td>{c.band_share === undefined ? "" : explore && temperatures.includes(c.temperature_k) ? "work it out" : `${(c.band_share * 100).toFixed(2)} %`}</td> : null}
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </figure>
  );
}
