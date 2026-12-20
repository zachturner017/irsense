// The design bench: the puzzle's unlocked controls, and the engine's preview of the design under test (reach per step,
// SNR against range, and on the imager page the day's temperatures). The preview never grades; Test-fire does.
import { useEffect, useMemo, useState } from "react";
import uPlot from "uplot";
import { fmt, series, theme, DASH } from "../format";
import { axis, Chart, vline } from "../plots/Chart";
import { preview, type LexiconEntry, type Preview, type Puzzle, type SaveGame, type Unlocked } from "./api";
import { choiceLabel, clock, keyLabel, reachText, type Lens } from "./lens";
import { useDark } from "./SpectrumPlot";
import { CoinLedger, searchTime } from "./Economy";

export function DesignControls({ puzzle, candidate, onSet, editable, lens, lexicon }: {
  puzzle: Puzzle; candidate: Record<string, unknown>; onSet: (id: string, v: unknown) => void; editable: boolean;
  lens: Lens; lexicon: LexiconEntry[];
}) {
  if (!puzzle.unlocked.length) return null;
  return (
    <section className="ws-design" aria-labelledby="ws-design-h" data-testid="ws-design">
      <h3 id="ws-design-h">The design bench</h3>
      {puzzle.unlocked.map((u) => <Control key={u.id} u={u} value={candidate[u.id]} onSet={onSet} editable={editable} lens={lens} lexicon={lexicon} />)}
    </section>
  );
}

function Control({ u, value, onSet, editable, lens, lexicon }: {
  u: Unlocked; value: unknown; onSet: (id: string, v: unknown) => void; editable: boolean; lens: Lens; lexicon: LexiconEntry[];
}) {
  const label = keyLabel(u.key, u.preset, u.control, lexicon, lens);
  if (u.choices) {
    return (
      <fieldset className="ws-control" disabled={!editable}>
        <legend>{label}</legend>
        {u.choices.map((c) => (
          <label key={c} className="ws-choice">
            <input type="radio" name={`ws-u-${u.id}`} checked={value === c} onChange={() => onSet(u.id, c)}
              data-testid={`ws-u-${u.id}-${c}`} /> {choiceLabel(c, lens)}
          </label>
        ))}
      </fieldset>
    );
  }
  const c = u.control;
  const lo = u.min ?? c?.min ?? 0, hi = u.max ?? c?.max ?? 1;
  const step = c?.step ?? (hi - lo) / 100;
  const v = typeof value === "number" ? value : lo;
  // lens widths and focal lengths read in millimetres, as a lensgrinder would say them
  const mm = c?.unit === "m" && !!u.key?.startsWith("optics.");
  const shown = u.key === "site.local_hour" ? clock(v) : mm ? `${fmt(v * 1000, 4)} mm` : `${fmt(v, 4)}${c?.unit ? ` ${c.unit}` : ""}`;
  return (
    <label className="ws-control ws-slider">
      <span>{label}</span>
      <input type="range" min={lo} max={hi} step={step} value={v} disabled={!editable}
        onChange={(e) => onSet(u.id, Number(e.target.value))} data-testid={`ws-u-${u.id}`} aria-valuetext={shown} />
      <output data-testid={`ws-u-${u.id}-value`}>{shown}</output>
    </label>
  );
}

/** Latest-wins preview of the design under test; null while a control is unset. */
export function usePreview(save: SaveGame | null, puzzle: Puzzle | null, candidate: Record<string, unknown>, ready: boolean) {
  const [p, setP] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const key = JSON.stringify(candidate);
  useEffect(() => {
    setP(null);
    if (!save || !puzzle || !ready || !puzzle.steps.length) return;
    let live = true;
    setBusy(true);
    const h = setTimeout(() => {
      preview(save, puzzle.id, candidate)
        .then((r) => { if (live) { setP(r); setErr(null); } })
        .catch((e: Error) => live && setErr(e.message))
        .finally(() => live && setBusy(false));
    }, 200);
    return () => {
      live = false;
      clearTimeout(h);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [save, puzzle, key, ready]);
  return { preview: p, busy, error: err };
}

export function PreviewView({ p, busy, error, showDiurnal, lens }: {
  p: Preview | null; busy: boolean; error: string | null; showDiurnal: boolean; lens: Lens;
}) {
  return (
    <section className="ws-preview" aria-labelledby="ws-preview-h" data-testid="ws-preview" aria-busy={busy}>
      <h3 id="ws-preview-h">{lens === "guild" ? "The glass on the bench" : "Preview"}</h3>
      {error ? <p className="banner error" role="alert">{error}</p> : null}
      {!p ? <p role="status" className="ws-note ws-loading">{busy ? "Working it out…" : "Set every control to see the preview."}</p> : (
        <>
          <table className="ws-table" data-testid="ws-preview-table">
            <caption>{lens === "guild" ? "Sighting reach" : "Detection range at Pd 0.9"} by step (no grade until you test-fire)</caption>
            <thead><tr><th scope="col">Step</th><th scope="col">Reach</th>{p.swapc ? <th scope="col">{lens === "guild" ? "Sweep of the sector" : "Revisit time"}</th> : null}</tr></thead>
            <tbody>
              {Object.entries(p.steps).map(([label, st]) => (
                <tr key={label}><td>{label}</td><td data-testid={`ws-reach-${label}`}>{reachText(st.range_pd90_km)}</td>
                  {p.swapc ? <td data-testid={`ws-revisit-${label}`}>{searchTime(st.revisit_s)}</td> : null}</tr>
              ))}
            </tbody>
          </table>
          {Object.values(p.steps).some((s) => s.envelope_notices.length) ? (
            <p className="banner warn" role="note">Outside what the model was built for: {Object.values(p.steps).flatMap((s) => s.envelope_notices.map((n) => n.reason)).join("; ")}</p>
          ) : null}
          {p.swapc ? <CoinLedger swapc={p.swapc} carry={p.carry} imposed={p.imposed} lens={lens} live /> : null}
          {showDiurnal && Object.values(p.steps)[0]?.diurnal ? <DiurnalPlot d={Object.values(p.steps)[0].diurnal!} lens={lens} /> : <ReachPlot p={p} lens={lens} />}
        </>
      )}
    </section>
  );
}

/** Where a Pd curve first drops below 0.9, by straight-line interpolation between sweep points (null: it never does
    inside the sweep). This is where the player reads that step's reach off the range axis. */
export function pd90Crossing(x: number[], pd: (number | null)[]): number | null {
  for (let i = 1; i < x.length; i++) {
    const a = pd[i - 1], b = pd[i];
    if (a == null || b == null) continue;
    if (a >= 0.9 && b < 0.9) return x[i - 1] + ((a - 0.9) / (a - b)) * (x[i] - x[i - 1]);
  }
  return null;
}

/** The probability-of-detection curve of each step against range, with the 0.9 line (Valley Fog's method). Where each
    curve drops below the line, a dot and a dotted drop to the range axis show where to read that step's reach; the
    caption says how to read it, since this is the first time the player meets the plot. */
export function PdPlot({ p, lens }: { p: Preview; lens: Lens }) {
  const dark = useDark();
  const steps = Object.entries(p.steps).filter(([, s]) => s.pd);
  const x = steps[0]?.[1].ranges_km ?? [];
  const data = useMemo(() => [x, ...steps.map(([, s]) => s.pd!)] as uPlot.AlignedData, [p]);   // eslint-disable-line react-hooks/exhaustive-deps
  const crossings = useMemo(() => steps.map(([, s]) => pd90Crossing(s.ranges_km, s.pd!)), [p]);   // eslint-disable-line react-hooks/exhaustive-deps
  const sig = `pd|${dark}|${steps.map(([l]) => l).join(",")}`;
  const chance = lens === "guild" ? "Chance of sighting" : "Probability of detection";
  const build = (w: number, h: number): uPlot.Options => {
    const t = theme();
    return {
      width: w, height: h,
      cursor: { drag: { x: false, y: false } },
      scales: { x: { time: false }, y: { range: [0, 1] } },
      // ticks close enough to read a reach of a few km to the nearest km or two, even on a phone
      axes: [axis(t, "Range (km)", { space: 28 }), axis(t, chance, { size: 56 })],
      series: [{ label: "Range", value: (_u, v) => `${fmt(v, 3)} km` },
        ...steps.map(([label], i) => ({ label, stroke: series(i), width: 2, dash: DASH[i % DASH.length], value: (_u: uPlot, v: number | null) => fmt(v, 2) }))],
      hooks: { draw: [(u: uPlot) => {
        const y = u.valToPos(0.9, "y", true);
        const bottom = u.bbox.top + u.bbox.height;
        const c = u.ctx;
        c.save(); c.strokeStyle = t.ink2; c.setLineDash([4, 4]); c.lineWidth = 1;
        c.beginPath(); c.moveTo(u.bbox.left, y); c.lineTo(u.bbox.left + u.bbox.width, y); c.stroke();
        // each step's reach: a dot where its curve leaves the line, and a dotted drop to the range axis
        crossings.forEach((r, i) => {
          if (r == null) return;
          const px = u.valToPos(r, "x", true);
          c.strokeStyle = series(i); c.fillStyle = series(i); c.setLineDash([2, 3]); c.lineWidth = 1.5;
          c.beginPath(); c.moveTo(px, y); c.lineTo(px, bottom); c.stroke();
          c.setLineDash([]); c.beginPath(); c.arc(px, y, 5 * devicePixelRatio, 0, 2 * Math.PI); c.fill();
        });
        c.restore();
      }] },
    };
  };
  if (!steps.length) return null;
  return (
    <figure className="ws-plot" data-testid="ws-pd-plot">
      <Chart signature={sig} build={build} data={data} height={240}
        ariaLabel={`${chance} against range for each step; the dashed grey line is 0.9, and a dot marks where each curve drops below it`} />
      <figcaption className="ws-note ws-plot-howto" data-testid="ws-pd-howto">
        <strong>How to read this plot.</strong>
        <ul>
          <li>Across: how far away the drake is, in km. Up: the chance the glass sights it (1 is every time).</li>
          <li>One line for each sky: {steps.map(([label], i) => `${label} ${i % DASH.length === 0 ? "solid" : "dashed"}`).join(", ")}.</li>
          <li>The dashed grey line is 0.9, nine sightings in ten. A sky's reach is where its line drops below it: follow the
            dot there straight down to the range axis and read the km.</li>
          <li>Tap or move over the plot to read each line's exact value at a range.</li>
        </ul>
      </figcaption>
    </figure>
  );
}

function ReachPlot({ p, lens }: { p: Preview; lens: Lens }) {
  const dark = useDark();
  const steps = Object.entries(p.steps);
  const x = steps[0][1].ranges_km;
  const same = steps.filter(([, s]) => s.ranges_km.length === x.length);
  // the imager's SNR is signed: below zero the drake shows darker than its background, so the log plot shows the size
  const data = useMemo(() => [x, ...same.map(([, s]) => s.snr.map((v) => (v === null ? null : Math.abs(v))))] as uPlot.AlignedData, [p]);   // eslint-disable-line react-hooks/exhaustive-deps
  const darker = same.filter(([, s]) => s.snr.some((v) => v !== null && v < 0)).map(([l]) => l);
  const yLabel = lens === "guild" ? "Signal ÷ crystal noise" : "Signal-to-noise ratio (size)";
  const sig = `reach|${dark}|${lens}|${same.map(([l]) => l).join(",")}`;
  const build = (w: number, h: number): uPlot.Options => {
    const t = theme();
    return {
      width: w, height: h,
      cursor: { drag: { x: false, y: false } },
      scales: { x: { time: false, distr: 3 }, y: { distr: 3 } },
      axes: [axis(t, "Range (km)"), axis(t, yLabel, { size: 56 })],
      series: [{ label: "Range", value: (_u, v) => `${fmt(v, 3)} km` },
        ...same.map(([label], i) => ({ label, stroke: series(i), width: 2, dash: DASH[i % DASH.length], value: (_u: uPlot, v: number | null) => fmt(v, 3) }))],
    };
  };
  return (
    <figure className="ws-plot" data-testid="ws-reach-plot">
      <Chart signature={sig} build={build} data={data} height={220}
        ariaLabel={`${yLabel} against range for each step; the table above gives the reach`} />
      <figcaption className="ws-note ws-plot-howto" data-testid="ws-reach-howto">
        <strong>How to read this plot.</strong>
        <ul>
          <li>Across: how far away the drake is, in km. Up: how far the drake's signal stands above the crystal's noise;
            each gridline up is ten times more.</li>
          {same.length > 1 ? <li>One line for each step: {same.map(([label], i) => `${label} ${i % DASH.length === 0 ? "solid" : "dashed"}`).join(", ")}.</li> : null}
          <li>The signal fades with distance, and the reach ends where it sinks too far into the noise. The table above
            gives each step's reach.</li>
          {darker.length ? <li data-testid="ws-darker">At {darker.join(", ")} the drake shows darker than what lies behind it (a
            negative signal); the plot shows the size of the contrast.</li> : null}
        </ul>
      </figcaption>
    </figure>
  );
}

function DiurnalPlot({ d, lens }: { d: NonNullable<Preview["steps"][string]["diurnal"]>; lens: Lens }) {
  const dark = useDark();
  const data = useMemo(() => [d.hours, d.target_k, d.background_k] as uPlot.AlignedData, [d]);
  const names = lens === "guild" ? ["the drake's skin", "the rock"] : ["Target skin temperature", "Background temperature"];
  const hourRef = useMemo(() => ({ current: d.hour }), []);   // eslint-disable-line react-hooks/exhaustive-deps
  hourRef.current = d.hour;
  const build = (w: number, h: number): uPlot.Options => {
    const t = theme();
    return {
      width: w, height: h,
      cursor: { drag: { x: false, y: false } },
      scales: { x: { time: false, range: () => [0, 24] } },
      axes: [axis(t, "Hour of the day (local solar time)", { values: (_u, vs) => vs.map((v) => (v == null ? "" : clock(v))) }),
        axis(t, "Temperature (K)", { size: 52 })],
      series: [{ label: "Hour", value: (_u, v) => (v == null ? "" : clock(v)) },
        { label: names[0], stroke: series(0), width: 2, value: (_u, v) => `${fmt(v, 4)} K` },
        { label: names[1], stroke: series(1), width: 2, dash: DASH[1], value: (_u, v) => `${fmt(v, 4)} K` }],
      hooks: { draw: [(u) => vline(u, hourRef.current, theme().ink2, [3, 3], clock(hourRef.current))] },
    };
  };
  return <figure className="ws-plot" data-testid="ws-diurnal-plot"><Chart signature={`diurnal|${dark}|${lens}`} build={build} data={data} height={220}
    redrawKey={d.hour} ariaLabel="The drake's skin and the rock's temperature through the day; the dashed line marks the hour you chose" /></figure>;
}
