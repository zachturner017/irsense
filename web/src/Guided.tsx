// Guided scenarios: a question, a few configurations to step through, and what the model says.
// The claims come from irsense.guided and are checked against the model in CI
// (tests/test_scenarios.py); this panel only applies the steps and records the ranges seen.
import type { GuidedScenario, Result } from "./api";
import { fmtKm } from "./format";
import { crossingText } from "./plots/RangePlots";

export interface GuidedRun {
  id: string;
  step: number;
  seen: Record<number, { pd90: Result["headline"]["range_pd90"]; res: Result }>;
  reveal: boolean;
}

export function GuidedMenu({ scenarios, value, onPick }: { scenarios: GuidedScenario[]; value: string; onPick: (id: string) => void }) {
  if (!scenarios.length) return null;
  return (
    <label className="preset">
      <span>Guided</span>
      <select value={value} aria-label="Guided scenario" data-testid="guided-menu" onChange={(e) => onPick(e.currentTarget.value)}>
        <option value="">(none)</option>
        {scenarios.map((s) => (
          <option key={s.id} value={s.id}>
            {s.title}
          </option>
        ))}
      </select>
    </label>
  );
}

export function GuidedPanel({ s, run, onStep, onReveal, onClose }: { s: GuidedScenario; run: GuidedRun; onStep: (i: number) => void; onReveal: () => void; onClose: () => void }) {
  const allSeen = s.steps.every((_, i) => run.seen[i]);
  return (
    <aside className="drawer guided" aria-label={`Guided: ${s.title}`} data-testid="guided">
      <header>
        <h2>{s.title}</h2>
        <button type="button" className="small" aria-label="Close guided scenario" onClick={onClose}>
          ✕
        </button>
      </header>
      <div className="drawer-body">
        <p>{s.question}</p>
        <p className="hint">Illustrative settings. Step 1 is pinned as the reference, so each later step is drawn against it.</p>
        <ol className="steps">
          {s.steps.map((st, i) => (
            <li key={i}>
              <button type="button" aria-pressed={run.step === i} data-testid={`guided-step-${i}`} onClick={() => onStep(i)}>
                {st.label}
              </button>
              <span className="val" data-testid={`guided-seen-${i}`}>
                {run.seen[i] ? (run.seen[i].pd90.status === "within" ? fmtKm(run.seen[i].pd90.value_km) : crossingText(run.seen[i].pd90, run.seen[i].res)) : run.step === i ? "computing…" : ""}
              </span>
            </li>
          ))}
        </ol>
        <p className="hint">Range at Pd 0.9 for each step, as computed when you visited it.</p>
        {run.reveal ? (
          <div className="claim" data-testid="guided-claim">
            <h3>What the model says</h3>
            <p>{s.claim}</p>
            <p className="hint">{s.look}</p>
            <p className="hint">This statement is checked against the model in the test suite on every change to the code.</p>
          </div>
        ) : (
          <button type="button" onClick={onReveal} data-testid="guided-reveal">
            {allSeen ? "Show what the model says" : "Skip to what the model says"}
          </button>
        )}
      </div>
    </aside>
  );
}
