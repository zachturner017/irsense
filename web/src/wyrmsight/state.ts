// The puzzle loop as a pure reducer (technical doc, "Game state machine"). No imports with side effects, so it runs
// under plain Node for its unit tests (state.test.ts).
//
//   brief -> predict -> design -> testfire -> debrief -> (pass) lock -> done
//                         ^-------- fail, revise ---------'
//   debrief (fail) -> showWorking -> testfire -> debrief with the working (costs the whole hint ladder, PLAN.md W28)
//
// The prediction is frozen once design starts; a failed debrief returns to design with the slate and design kept.
// ``candidate`` is the design under test (unlocked id -> value); a reopened decision starts pre-filled with its old one.

export type Phase = "brief" | "predict" | "design" | "testfire" | "debrief" | "locking" | "done";

export interface LoopState {
  puzzle: string;
  phase: Phase;
  prediction: unknown;
  answers: Record<string, string>;      // as typed on the slate (percent for shares; "id:lo" and "id:hi" for intervals)
  candidate: Record<string, unknown>;
  hintsShown: number;
  workingShown: boolean;
  verdict: VerdictLite | null;
  error: string | null;
}

export interface VerdictLite {
  passed: boolean;
}

export type Event =
  | { type: "start"; puzzle: string; candidate?: Record<string, unknown> }
  | { type: "set"; id: string; value: unknown }
  | { type: "resume"; draft: Draft }
  | { type: "toPredict" }
  | { type: "predict"; value: unknown }
  | { type: "commitPrediction" }
  | { type: "answer"; id: string; text: string }
  | { type: "hint"; max: number }
  | { type: "showWorking"; max: number }
  | { type: "testfire" }
  | { type: "verdict"; verdict: VerdictLite }
  | { type: "revise" }
  | { type: "lock" }
  | { type: "locked" }
  | { type: "error"; message: string };

export function initial(puzzle: string, candidate: Record<string, unknown> = {}): LoopState {
  return { puzzle, phase: "brief", prediction: null, answers: {}, candidate: { ...candidate }, hintsShown: 0, workingShown: false,
    verdict: null, error: null };
}

export function reduce(s: LoopState, e: Event): LoopState {
  switch (e.type) {
    case "start":
      return initial(e.puzzle, e.candidate);
    case "resume": {
      // a reload resumes the puzzle where it was left; a test-fire in flight or a debrief returns to the design (the
      // verdict is not saved: test-fire again), and nothing resumes past a committed prediction without one
      const d = e.draft;
      if (d.puzzle !== s.puzzle) return s;
      const committed = d.prediction !== null && d.prediction !== undefined;
      const phase: Phase = d.phase === "brief" ? "brief" : d.phase === "predict" || !committed ? "predict" : "design";
      return { ...s, phase, prediction: committed ? d.prediction : null, answers: { ...(d.answers ?? {}) },
        candidate: { ...s.candidate, ...(d.candidate ?? {}) }, hintsShown: Math.max(0, d.hintsShown ?? 0),
        workingShown: d.workingShown === true };
    }
    case "set":
      return s.phase === "design" ? { ...s, candidate: { ...s.candidate, [e.id]: e.value } } : s;
    case "toPredict":
      return s.phase === "brief" ? { ...s, phase: "predict" } : s;
    case "predict":
      return s.phase === "predict" ? { ...s, prediction: e.value } : s;           // frozen after this phase
    case "commitPrediction":
      return s.phase === "predict" && s.prediction !== null ? { ...s, phase: "design" } : s;
    case "answer":
      return s.phase === "design" ? { ...s, answers: { ...s.answers, [e.id]: e.text } } : s;
    case "hint":
      return s.phase === "design" || s.phase === "debrief" ? { ...s, hintsShown: Math.min(s.hintsShown + 1, e.max) } : s;
    case "showWorking":
      return s.phase === "debrief" && s.verdict && !s.verdict.passed
        ? { ...s, phase: "testfire", hintsShown: Math.max(s.hintsShown, e.max), workingShown: true, error: null } : s;
    case "testfire":
      return s.phase === "design" ? { ...s, phase: "testfire", error: null } : s;
    case "verdict":
      return s.phase === "testfire" ? { ...s, phase: "debrief", verdict: e.verdict } : s;
    case "revise":
      return s.phase === "debrief" && s.verdict && !s.verdict.passed ? { ...s, phase: "design", verdict: null } : s;
    case "lock":
      return s.phase === "debrief" && s.verdict?.passed ? { ...s, phase: "locking", error: null } : s;
    case "locked":
      return s.phase === "locking" ? { ...s, phase: "done" } : s;
    case "error":
      // a failed call returns to the phase that made it
      return { ...s, error: e.message, phase: s.phase === "testfire" ? "design" : s.phase === "locking" ? "debrief" : s.phase };
  }
}

/** Parse a slate entry typed in percent into a fraction; null when it is not a finite number. */
export function percentToFraction(text: string): number | null {
  const t = text.trim().replace(",", ".");
  if (!/^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/.test(t)) return null;
  const v = Number(t);
  return Number.isFinite(v) ? v / 100 : null;
}

/** Parse a plain number typed on the slate; null when it is not a finite number. */
export function parseNumber(text: string): number | null {
  const t = text.trim().replace(",", ".");
  if (!/^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/.test(t)) return null;
  const v = Number(t);
  return Number.isFinite(v) ? v : null;
}

/** What a reload needs to resume the puzzle in progress (kept in the save's position, not in the ledger). */
export interface Draft {
  puzzle: string;
  phase: Phase;
  prediction: unknown;
  answers: Record<string, string>;
  candidate: Record<string, unknown>;
  hintsShown: number;
  workingShown: boolean;
}

export function toDraft(s: LoopState): Draft {
  return { puzzle: s.puzzle, phase: s.phase, prediction: s.prediction, answers: s.answers, candidate: s.candidate,
    hintsShown: s.hintsShown, workingShown: s.workingShown };
}
