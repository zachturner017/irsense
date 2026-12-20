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
  reason: Reason;                       // "What makes you think so?" (UX item 2), kept for the debrief
  answers: Record<string, string>;      // as typed on the slate (percent for shares; "id:lo" and "id:hi" for intervals)
  candidate: Record<string, unknown>;
  hintsShown: number;
  workingShown: boolean;
  verdict: VerdictLite | null;
  error: string | null;
  predictPrompt?: string | null;        // the question the prediction answered, saved so a reworded question is noticed
}

/** A reason picked from the puzzle's options (id) and/or written in the player's own words (text). */
export interface Reason {
  id: string | null;
  text: string;
}

export function hasReason(r: Reason | undefined): boolean {
  return !!r && (r.id !== null || r.text.trim() !== "");
}

/** The puzzle's current prediction rules, so a resumed draft can be checked against them. */
export interface PredictSpec {
  kind: string;
  choices: string[] | null;
  reasons?: { id: string }[];
  prompt?: string;
}

/** Whether a saved prediction still fits the puzzle as it is now (the content can change after a save was made). */
export function predictionFits(value: unknown, spec: PredictSpec): boolean {
  if (value === null || value === undefined) return false;
  if (spec.choices && !spec.choices.includes(value as string)) return false;
  if (spec.kind === "number" && (typeof value !== "number" || !Number.isFinite(value))) return false;
  return true;
}

export interface VerdictLite {
  passed: boolean;
}

export type Event =
  | { type: "start"; puzzle: string; candidate?: Record<string, unknown> }
  | { type: "set"; id: string; value: unknown }
  | { type: "resume"; draft: Draft; none?: boolean; predict?: PredictSpec }
  | { type: "toPredict"; none?: boolean }
  | { type: "predict"; value: unknown }
  | { type: "reason"; id?: string | null; text?: string }
  | { type: "commitPrediction"; prompt?: string }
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
  return { puzzle, phase: "brief", prediction: null, reason: { id: null, text: "" }, answers: {}, candidate: { ...candidate }, hintsShown: 0, workingShown: false,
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
      // (``none``: the puzzle is a pure calculation with nothing to predict, so it resumes in the design)
      // A save made before the puzzle's prediction changed (ch2-p1 once asked yes/no; it now asks for a glow-colour)
      // holds a value the judge refuses, so a stale prediction is dropped and the player predicts again. A reason picked
      // from a list that no longer has it goes with it.
      // A pick can also outlive its question when the choices stay the same: ch2-p1 once asked about the Frostmarch
      // and now asks about the Steaming South, with the same two glow-colours (PLAN.md W62). A save that kept the
      // question it answered is checked against the question now; an older save without one is caught when its picked
      // reason is no longer listed, since a reworded question comes with new reasons.
      const knownReason = (id: string) => !e.predict?.reasons || e.predict.reasons.some((r) => r.id === id);
      const reworded = typeof d.predictPrompt === "string" && typeof e.predict?.prompt === "string"
        ? d.predictPrompt !== e.predict.prompt
        : typeof d.reason?.id === "string" && !knownReason(d.reason.id);
      const stale = !e.none && !!e.predict && d.prediction !== null && d.prediction !== undefined
        && (!predictionFits(d.prediction, e.predict) || reworded);
      const committed = e.none === true || (!stale && d.prediction !== null && d.prediction !== undefined);
      const phase: Phase = d.phase === "brief" ? "brief" : e.none ? "design" : d.phase === "predict" || !committed ? "predict" : "design";
      const reason = stale ? { id: null, text: "" } : d.reason && typeof d.reason === "object"
        ? { id: typeof d.reason.id === "string" && knownReason(d.reason.id) ? d.reason.id : null,
          text: typeof d.reason.text === "string" ? d.reason.text : "" } : { id: null, text: "" };
      // a committed prediction whose only reason was dropped goes back to predict, keeping the pick, for a new reason
      const lostReason = !stale && !e.none && typeof d.reason?.id === "string" && !knownReason(d.reason.id) && !hasReason(reason);
      return { ...s, phase: lostReason && phase === "design" ? "predict" : phase, prediction: committed && !e.none ? d.prediction : null, reason,
        predictPrompt: committed && !e.none && typeof d.predictPrompt === "string" ? d.predictPrompt : null, answers: { ...(d.answers ?? {}) },
        candidate: { ...s.candidate, ...(d.candidate ?? {}) }, hintsShown: Math.max(0, d.hintsShown ?? 0),
        workingShown: d.workingShown === true };
    }
    case "set":
      return s.phase === "design" ? { ...s, candidate: { ...s.candidate, [e.id]: e.value } } : s;
    case "toPredict":
      // predict: none goes straight to the design (UX item 2)
      return s.phase === "brief" ? { ...s, phase: e.none ? "design" : "predict" } : s;
    case "predict":
      return s.phase === "predict" ? { ...s, prediction: e.value } : s;           // frozen after this phase
    case "reason":
      return s.phase === "predict" ? { ...s, reason: { id: e.id === undefined ? s.reason.id : e.id, text: e.text ?? s.reason.text } } : s;
    case "commitPrediction":
      return s.phase === "predict" && s.prediction !== null && hasReason(s.reason)
        ? { ...s, phase: "design", predictPrompt: e.prompt ?? null } : s;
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
  reason?: Reason;
  answers: Record<string, string>;
  candidate: Record<string, unknown>;
  hintsShown: number;
  workingShown: boolean;
  predictPrompt?: string | null;
}

export function toDraft(s: LoopState): Draft {
  return { puzzle: s.puzzle, phase: s.phase, prediction: s.prediction, reason: s.reason, answers: s.answers, candidate: s.candidate,
    hintsShown: s.hintsShown, workingShown: s.workingShown, ...(s.predictPrompt ? { predictPrompt: s.predictPrompt } : {}) };
}
