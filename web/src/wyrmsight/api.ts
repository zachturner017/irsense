// Typed client for /api/wyrmsight. The browser owns the save game; every call that needs the design sends it.
export type SaveGame = {
  format: string;
  campaign: { id: string; version: string; content_hash: string };
  engine: Record<string, unknown>;
  player: { lens?: string };
  position: { chapter?: number; puzzle?: string | null; state?: string };
  pending_requests: unknown[];
  ledger: LedgerEntry[];
};

export interface LedgerEntry {
  seq: number;
  puzzle: string;
  page: string;
  design: Record<string, unknown>;
  diff: Record<string, unknown>;
  rationale: string;
  prediction: { kind: string; value: unknown; correct: boolean | null } | null;
  result: { passed: boolean; margin: number | null; stars: Record<string, number> } | null;
  hints_used: number;
}

export interface PuzzleSummary {
  id: string;
  chapter: number;
  title: string;
  type: string;
  page: string;
  mentor: string;
  graded: boolean;
  gradeable: boolean;
}

export interface Campaign {
  id: string;
  version: string;
  title: string;
  content_hash: string;
  chapters: {
    id: string; number: number; title: string; beat: string; proving: string; prologue: boolean; puzzles: PuzzleSummary[];
    sequence: { kind: "lesson" | "puzzle"; id: string; title: string }[];
  }[];
  mentors: Record<string, { name: string; role: string }>;
  new_save: SaveGame;
}

export interface AnswerSpec {
  id: string;
  kind: string;
  metric: string;
  prompt: string;
  unit: string | null;
  args: Record<string, number | string>;
  tolerance: { rel?: number; abs?: number };
}

export interface Puzzle extends PuzzleSummary {
  brief: string;
  predict: { kind: string; prompt: string; choices: string[] | null; unit: string | null };
  answer: AnswerSpec[];
  steps: string[];
  hints: string[];
  hint_ladder: { tier: string; text: string; equation?: EquationCard | string }[];
  locks: string[];
  story: string;
  teaches: string[];
  equations: (EquationCard & { support: string[] })[];
  method: Method | null;
}

export interface EquationCard {
  id: string;
  name: string;
  concept: string;
  latex: string;
  plain: string;
  symbols: { symbol: string; meaning: string }[];
  card: string | null;
  derivation: { text: string; calc: string | null }[];
  worked_example: { given: Record<string, number>; result: number; text: string } | null;
}

export type Method =
  | { kind: "slice_table"; args: Record<string, number>; slices: { lo_um: number; hi_um: number; fraction: number }[] }
  | { kind: "spectrum_plot"; args: { temperatures_k: number[] } }
  | { kind: "page_plot"; args: { plot: string } };

export type LessonSection =
  | { kind: "text"; text: string }
  | { kind: "plot"; plot: string; args: { temperatures_k: number[] } }
  | { kind: "equation" | "derivation"; equation: EquationCard };

export interface Lesson {
  id: string;
  chapter: number;
  title: string;
  mentor: string;
  story: string;
  teaches: { id: string; name: string }[];
  sections: LessonSection[];
}

export interface Spectrum {
  lam_um: number[];
  curves: { temperature_k: number; radiance: number[]; peak_um: number; band_share?: number }[];
  band: [number, number] | null;
  wien_b_um_k: number;
  unit: string;
}

export interface AnswerVerdict {
  id: string;
  given: number | null;
  passed: boolean;
  off: "high" | "low" | null;
  reference: number | null;
  working: { equation: string; steps: string[]; functions: string[] } | null;
  tolerance: { rel?: number; abs?: number };
}

export interface Verdict {
  puzzle: string;
  passed: boolean;
  margin: number | null;
  stars: { margin: number; insight: number };
  answers: AnswerVerdict[];
  requirements: { metric: string; step: string; passed: boolean; ratio: number }[];
  validity_gate: { step: string; reason: string }[];
  prediction: { kind: string; value: unknown; correct: boolean | null; answer: string | null };
  graded?: boolean;
  debrief: { misconceptions: { id: string; text: string }[]; explain: string[] };
}

export interface Judging {
  puzzle: string;
  answers: Record<string, number>;
  prediction: unknown;
  hints_used: number;
  candidate?: Record<string, unknown>;
  show_working?: boolean;
}

async function call<T>(url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, body === undefined ? undefined : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!r.ok) {
    let msg = `HTTP ${r.status}`;
    try {
      msg = ((await r.json()) as { detail?: string }).detail ?? msg;
    } catch {
      /* not JSON */
    }
    throw new Error(msg);
  }
  return (await r.json()) as T;
}

export const fetchCampaign = () => call<Campaign>("api/wyrmsight/campaign");
export const fetchPuzzle = (id: string) => call<Puzzle>(`api/wyrmsight/puzzle/${encodeURIComponent(id)}`);
export const judge = (save: SaveGame, j: Judging) => call<Verdict>("api/wyrmsight/judge", { save, ...j });
export const lock = (save: SaveGame, j: Judging, rationale: string) =>
  call<{ save: SaveGame; verdict: Verdict; requests: unknown[] }>("api/wyrmsight/lock", { save, ...j, rationale });

export const fetchLesson = (id: string) => call<Lesson>(`api/wyrmsight/lesson/${encodeURIComponent(id)}`);
export function fetchSpectrum(temps: number[], band: [number, number] | null): Promise<Spectrum> {
  const q = new URLSearchParams();
  for (const t of temps) q.append("t", String(t));
  if (band) {
    q.set("lo", String(band[0]));
    q.set("hi", String(band[1]));
  }
  return call<Spectrum>(`api/wyrmsight/spectrum?${q.toString()}`);
}
/** Check a guided (ungraded) step: the verdict always carries the engine's number and working. */
export const checkStep = (puzzle: string, answers: Record<string, number>, hints_used: number) =>
  call<Verdict>("api/wyrmsight/check", { puzzle, answers, hints_used });

const PROLOGUE_KEY = "wyrmsight.prologue.v1";

/** Prologue progress lives beside the save, not in it: nothing in the Prologue is a ledger decision (PLAN.md W31). */
export interface PrologueProgress { step: number; done: boolean }

export function parsePrologue(raw: string | null, steps: number): PrologueProgress {
  try {
    const p = raw ? (JSON.parse(raw) as Partial<PrologueProgress>) : {};
    const step = Number.isInteger(p.step) && (p.step as number) >= 0 ? Math.min(p.step as number, Math.max(steps - 1, 0)) : 0;
    return { step, done: p.done === true };
  } catch {
    return { step: 0, done: false };
  }
}

export function loadPrologue(steps: number): PrologueProgress {
  try {
    return parsePrologue(localStorage.getItem(PROLOGUE_KEY), steps);
  } catch {
    return { step: 0, done: false };
  }
}

export function storePrologue(p: PrologueProgress): void {
  try {
    localStorage.setItem(PROLOGUE_KEY, JSON.stringify(p));
  } catch {
    /* ignore */
  }
}

const KEY = "wyrmsight.save.v1";

/** Autosave to browser storage; storage may be unavailable or full, which is not an error for the game. */
export function storeSave(save: SaveGame): boolean {
  try {
    localStorage.setItem(KEY, JSON.stringify(save));
    return true;
  } catch {
    return false;
  }
}

export function loadStoredSave(): SaveGame | null {
  try {
    const s = localStorage.getItem(KEY);
    return s ? (JSON.parse(s) as SaveGame) : null;
  } catch {
    return null;
  }
}

export function clearStoredSave(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    /* ignore */
  }
}
