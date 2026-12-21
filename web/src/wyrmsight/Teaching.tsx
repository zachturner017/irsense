// Shared teaching blocks: story paragraphs, reference cards, "work it through" derivations, methods (slice table,
// spectrum) and the hint ladder. Used by the Prologue and by graded puzzles.
import { SpecSheet } from "./Economy";
import { useState } from "react";
import type { EquationCard, Method, Puzzle } from "./api";
import { SpectrumPlot } from "./SpectrumPlot";
import { Tex } from "./Tex";

export function Paragraphs({ text, testId }: { text: string; testId?: string }) {
  if (!text.trim()) return null;
  return <div className="ws-story ws-paper" data-testid={testId}>{text.split(/\n\s*\n/).map((p, i) => <p key={i}>{p}</p>)}</div>;
}

/** "Work it through": one small step at a time, revealed on demand. */
export function Derivation({ eq }: { eq: EquationCard }) {
  const [n, setN] = useState(0);
  return (
    <details className="ws-derivation" data-testid="ws-derivation">
      <summary>Work it through: {eq.name}</summary>
      <ol>
        {eq.derivation.slice(0, n).map((s, i) => (
          <li key={i}>{s.text}{s.calc ? <Tex tex={s.calc} /> : null}</li>
        ))}
      </ol>
      {n < eq.derivation.length
        ? <button type="button" onClick={() => setN(n + 1)} data-testid="ws-derive-next">{n === 0 ? "Start" : "Next step"} ({n}/{eq.derivation.length})</button>
        : <EquationCardView eq={eq} />}
    </details>
  );
}

/** A reference card in reading order (UX item 8): words, the equation, one line with numbers put in, the symbols. */
export function EquationCardView({ eq }: { eq: EquationCard }) {
  return (
    <section className="ws-eqcard" aria-label={`Reference card: ${eq.name}`} data-testid={`ws-card-${eq.id}`}>
      <h4>Reference card: {eq.name}</h4>
      {eq.card ? <p className="ws-eq-words" data-part="words">{eq.card}</p> : null}
      <div className="ws-eq-equation" data-part="equation"><Tex tex={eq.latex} /></div>
      {eq.substitution ? (
        <div className="ws-eq-sub" data-part="substitution">
          <span className="ws-eq-label">{eq.substitution.source === "puzzle" ? "With this puzzle's numbers:" : "For example:"}</span>
          <Tex tex={eq.substitution.tex} />
        </div>
      ) : null}
      <ul className="ws-symbols" data-part="symbols" aria-label="Symbols">
        {eq.symbols.map((s) => <li key={s.tex}><Tex tex={s.tex} inline />: {s.meaning}</li>)}
      </ul>
    </section>
  );
}

/** The slice rows a puzzle needs: those overlapping an answer's band, plus one row either side for context. */
export function neededSlices(slices: { lo_um: number; hi_um: number }[], bands: [number, number][]): Set<number> {
  const keep = new Set<number>();
  slices.forEach((r, i) => {
    if (bands.some(([lo, hi]) => r.hi_um > lo && r.lo_um < hi)) [i - 1, i, i + 1].forEach((j) => j >= 0 && j < slices.length && keep.add(j));
  });
  return keep;
}

export function MethodView({ method, bands = [], peaks = false }: { method: Method; bands?: [number, number][]; peaks?: boolean }) {
  const [all, setAll] = useState(false);
  if (method.kind === "spectrum_plot") return <SpectrumPlot id="method" temperatures={method.args.temperatures_k} peaks={peaks} />;
  if (method.kind === "slice_table") {
    const keep = neededSlices(method.slices, bands);
    const trimmed = bands.length > 0 && keep.size < method.slices.length;
    const rows: (typeof method.slices[number] | null)[] = [];
    method.slices.forEach((r, i) => {
      if (!trimmed || all || keep.has(i)) rows.push(r);
      else if (rows[rows.length - 1] !== null) rows.push(null);              // one "…" row per gap
    });
    return (
      <div>
        <table className="ws-table ws-slices" data-testid="ws-slice-table">
          <caption>Share of a {method.args.temperature_k} K body's glow in each one-micron slice</caption>
          <thead><tr><th scope="col">Slice</th><th scope="col">Share of all its glow</th></tr></thead>
          <tbody>
            {rows.map((r, i) => r ? (
              <tr key={r.lo_um} data-testid={`ws-slice-${r.lo_um}`}><th scope="row">{r.lo_um}–{r.hi_um} µm</th><td>{(r.fraction * 100).toFixed(2)} %</td></tr>
            ) : <tr key={`gap-${i}`} className="ws-gap" aria-hidden="true"><td colSpan={2}>…</td></tr>)}
          </tbody>
        </table>
        {trimmed ? (
          <button type="button" onClick={() => setAll(!all)} data-testid="ws-slices-all" aria-expanded={all}>
            {all ? "Show only the slices you need" : `Show all ${method.slices.length} slices`}
          </button>
        ) : null}
      </div>
    );
  }
  if (method.kind === "spec_sheet") return <SpecSheet rows={method.rows} title={typeof method.args.title === "string" ? method.args.title : undefined} />;
  return <p className="ws-note">Read the {method.args.plot} plot.</p>;
}


const TIER_LABEL: Record<string, string> = { nudge: "A nudge", equation: "The equation", worked_example: "A worked example", first_step: "The first step" };

/** The hint ladder, climbed one tier at a time; the equation tier shows its reference card. */
export function HintLadder({ puzzle, shown, onHint, canAsk = true }: { puzzle: Puzzle; shown: number; onHint: () => void; canAsk?: boolean }) {
  const ladder = puzzle.hint_ladder;
  return (
    <div className="ws-hints" data-testid="ws-hints">
      {ladder.slice(0, shown).map((h, i) => (
        <div key={i} className="ws-hint" data-testid={`ws-hint-${h.tier}`}>
          <strong>Hint {i + 1}, {TIER_LABEL[h.tier] ?? h.tier}:</strong>{" "}
          {h.tier === "equation" && typeof h.equation === "object" ? <EquationCardView eq={h.equation} /> : h.text}
        </div>
      ))}
      {shown < ladder.length && canAsk
        ? <button type="button" onClick={onHint} data-testid="ws-hint">Ask for a hint ({shown}/{ladder.length})</button>
        : null}
    </div>
  );
}
