// Typed client for /api/wyrmsight. The browser owns the save game; every call that needs the design sends it.
export type SaveGame = {
  format: string;
  campaign: { id: string; version: string; content_hash: string };
  engine: Record<string, unknown>;
  player: { lens?: string };
  position: { chapter?: number; puzzle?: string | null; state?: string; draft?: import("./state").Draft;
    /** the puzzle left mid-way when the player went to a side quest, or back (sideQuest.ts) */
    parked?: import("./state").Draft };
  pending_requests: PendingRequest[];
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
  supersedes?: number | null;
  reopened_by?: string | null;
  answers?: Record<string, unknown> | null;
  /** the side quest it belongs to, whose instrument is its own */
  quest?: string | null;
}

export interface Regrade {
  regraded: { seq: number; puzzle: string; before: { passed?: boolean; stars?: Record<string, number> };
    after: { passed: boolean; stars: Record<string, number> }; changed: boolean }[];
  skipped: { seq: number; puzzle: string; reason: string }[];
  flagged: boolean;
  now_failing: string[];
  requests: ChangeRequest[];
}

export interface ReplayOut {
  save: SaveGame;
  engine: { changed: boolean; differences: string[] };
  content: { changed: boolean };
  regrade: Regrade | null;
  progress: { locked: string[]; total: number; next: string | null };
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
  /** unit of each unlocked control ("m", "h"), so a locked choice reads "6000 m" */
  units?: Record<string, string | null>;
  /** the earlier puzzles, in any chapter, whose locked choices this one tests (a Proving's bench lists them) */
  depends_on?: string[];
}

export interface Campaign {
  id: string;
  version: string;
  title: string;
  content_hash: string;
  chapters: {
    id: string; number: number; title: string; beat: string; proving: string; prologue: boolean; puzzles: PuzzleSummary[];
    /** each item names its mentor too, so a lesson or step can head its card before its own text arrives */
    sequence: { kind: "lesson" | "puzzle"; id: string; title: string; mentor: string }[];
    /** the closing scene at the chapter's end, where the chapter has one: story only, no numbers */
    outro?: ChapterOutro | null;
    /** a side quest: the Proving whose lock opens it (null or missing: a main chapter) */
    quest_after?: string | null;
  }[];
  /** told after the last Proving: scenes only (story.ts) */
  story_chapters: StoryChapter[];
  mentors: Record<string, { name: string; role: string }>;
  lexicon: LexiconEntry[];
  /** codex pages (one per breed); each opens once the chapter that meets the breed is done (Chapter 1 UX item 5) */
  codex?: { id: string; name: string; kind: string }[];
  new_save: SaveGame;
}

/** A chapter told as story only (Chapters 5 to 7): no puzzles, no numbers. */
export interface StoryChapter {
  id: string;
  number: number;
  title: string;
  beat: string;
  scenes: { title: string; mentor: string; place: string; story: string; voices: { mentor: string; text: string }[] }[];
}

export interface ChapterOutro {
  title: string;
  /** who tells the story */
  mentor: string;
  /** paragraphs, separated by a blank line */
  story: string;
  /** a line from each mentor whose puzzle the chapter pays off */
  voices: { mentor: string; text: string }[];
}

export interface LexiconEntry {
  term: string;
  real: string;
  key: string | null;
  preset: string | null;
  output: string | null;
  page: string | null;
}

export interface Control {
  key: string;
  label: string;
  unit: string | null;
  min: number | null;
  max: number | null;
  step: number | null;
  help?: string;
  default?: unknown;
}

export interface Unlocked {
  id: string;
  key: string | null;
  preset: string | null;
  choices: string[] | null;
  min: number | null;
  max: number | null;
  control?: Control;
}

export interface PendingRequest {
  id: string;
  proving: string;
  reopens: string[];
  offer_reference: { designs: Record<string, Record<string, unknown>>; insight_cost: boolean } | null;
}

export interface Range {
  value_km: number;
  status: "within" | "beyond" | "never";
}

export interface PreviewStep {
  ranges_km: number[];
  snr: (number | null)[];
  /** IRST page: probability of detection against range */
  pd?: (number | null)[];
  range_pd90_km: Range;
  range_pd50_km: Range;
  /** IRST page: time to search the whole field of regard once, in seconds */
  revisit_s?: number | null;
  envelope_notices: { keys: string[]; reason: string }[];
  diurnal?: { hours: number[]; target_k: number[]; background_k: number[]; crossover_hours: number[]; hour: number };
}

/** SWaP-C of a design (economy.yaml): game-layer rules of thumb, always shown with a coin, never as physics */
export interface Swapc {
  weight_kg: number;
  power_w: number;
  size_l: number;
  cost_silver: number;
  elements: number;
  gimbal: string;
  patrol_h?: number;          // hours of fuel weighed (Chapter 4 on); 0 before
  parts: Record<string, { weight_kg: number; power_w: number; cost_silver: number }>;
}

export interface Carry { drake: string; limit_kg: number; weight_kg: number; passed: boolean; ratio: number }

/** A design rule the economy imposed before the simulator ran */
export interface Imposed { rule: string; key: string; value: number; was: number; text: string }

export interface Preview {
  puzzle: string;
  page: string;
  steps: Record<string, PreviewStep>;
  swapc?: Swapc | null;
  carry?: Carry | null;
  imposed?: Imposed[];
}

export interface Stage {
  stage: string;
  label: string;
  effect: number;
  changed: boolean;
}

export interface Attribution {
  separable: boolean;
  reason?: string;
  old?: number;
  new?: number;
  unit?: string;
  /** where an SNR comparison is made when a reach runs past the sweep (unit dB) */
  range_km?: number;
  stages: Stage[];
}

export interface StepAttribution {
  comparisons: (Attribution & { from_step: string; to_step: string })[];
  reason?: string;
}

export interface ChangeRequest {
  id: string;
  kind: "scripted" | "design";
  title: string;
  text: string | null;
  pass_text?: string | null;
  passed: boolean;
  proving: string;
  proving_title: string;
  step: string | null;
  // metric "carry_kg": step is null, value the weight in kg and required the carry limit (Chapter 4's long patrols)
  failing: { step: string | null; metric: string; value: Range | number | null; required: number | null; reason?: string }[];
  attribution: Attribution & { from?: { step: string }; to?: { step: string } };
  dominant_stage: string | null;
  mentors: { id: string; name: string; role: string }[];
  reopens: { puzzle: string; title: string; design: Record<string, unknown>; best_passes: boolean }[];
  offer_reference: PendingRequest["offer_reference"];
  waived: boolean;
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

/** The mentor's closing word after the Prologue's last step, before Chapter 1: story only, no numbers. */
export interface Handoff {
  title: string;
  /** paragraphs, separated by a blank line */
  story: string;
}

export interface Puzzle extends PuzzleSummary {
  brief: string;
  /** the Prologue's last step only */
  handoff?: Handoff | null;
  predict: { kind: string; prompt: string; choices: string[] | null; unit: string | null; reasons: { id: string; text: string }[] };
  learning?: boolean;                 // hints and the working cost no stars (UX item 4)
  stars_note?: string | null;         // the stars rule, shown once before it first applies
  answer: AnswerSpec[];
  steps: string[];
  unlocked: Unlocked[];
  requirement: { metric: string; op: string; value: number; steps: string[] | null }[];
  /** Chapter 3 on: the drake's carry limit (a guild rule of thumb, economy.yaml) */
  carry?: { drake: string; limit_kg: number } | null;
  hints: string[];
  hint_ladder: { tier: string; text: string; equation?: EquationCard | string }[];
  locks: string[];
  story: string;
  teaches: string[];
  equations: (EquationCard & { support: string[]; in_use: boolean })[];
  method: Method | null;
}

export interface EquationCard {
  id: string;
  name: string;
  concept: string;
  latex: string;
  plain: string;
  card: string | null;
  /** the equation once with numbers put in (no result): this puzzle's first numbers, else the worked example's */
  substitution: { tex: string; source: "puzzle" | "example" } | null;
  symbols: { tex: string; meaning: string }[];
  derivation: { text: string; calc: string | null }[];
  worked_example: { given: Record<string, number>; result: number; text: string } | null;
}

export type Method =
  | { kind: "slice_table"; args: Record<string, number>; slices: { lo_um: number; hi_um: number; fraction: number }[] }
  | { kind: "spectrum_plot"; args: { temperatures_k: number[] } }
  | { kind: "page_plot"; args: { plot: string } }
  | { kind: "spec_sheet"; args: Record<string, unknown>; rows: { label: string; key: string; value: number; unit: string | null }[] };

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
  slip?: string | null;               // what a wrong answer is made of (UX item 4)
  reference: number | null;
  working: { equation: string; steps: string[]; functions: string[] } | null;
  tolerance: { rel?: number; abs?: number };
}

export interface Verdict {
  puzzle: string;
  passed: boolean;
  margin: number | null;
  stars: { margin: number; insight: number; thrift?: number };
  answers: AnswerVerdict[];
  requirements: { metric: string; step: string; passed: boolean; ratio: number; required: number; value: Range | number | null }[];
  validity_gate: { step: string; reason: string }[];
  prediction: { kind: string; value: unknown; correct: boolean | null; answer: string | null;
    reason: { id: string | null; text: string | null; own: string | null; note: string | null } | null };
  graded?: boolean;
  learning?: boolean;
  debrief: { misconceptions: { id: string; text: string }[]; explain: string[] };
  imposed?: Imposed[];
  swapc?: Swapc | null;
  carry?: Carry | null;
  /** spend against the chapter's budget (economy.yaml), for puzzles with thrift stars */
  thrift?: Thrift | null;
}

export interface Thrift {
  spend: number;
  binding: "weight_kg" | "power_w" | "cost_silver";
  shares: Record<string, number>;
  budget: Record<string, number>;
  cutoffs: number[];
}

export interface Judging {
  puzzle: string;
  answers: Record<string, number | [number, number]>;
  prediction: unknown;
  reason?: { id?: string; text?: string } | null;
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

/** The campaign, with its side quests joined to the end of ``chapters`` (each has ``quest_after``; see sideQuest.ts), so a
 * puzzle or lesson is looked up the same way wherever it belongs. */
export const fetchCampaign = () => call<Campaign & { side_quests?: Campaign["chapters"] }>("api/wyrmsight/campaign")
  .then(({ side_quests, ...c }): Campaign => ({ ...c, chapters: [...c.chapters, ...(side_quests ?? [])] }));
export const fetchPuzzle = (id: string) => call<Puzzle>(`api/wyrmsight/puzzle/${encodeURIComponent(id)}`);
export const judge = (save: SaveGame, j: Judging) => call<Verdict>("api/wyrmsight/judge", { save, ...j });
export const lock = (save: SaveGame, j: Judging, rationale: string, reopened_by: string | null = null) =>
  call<{ save: SaveGame; verdict: Verdict; requests: ChangeRequest[] }>("api/wyrmsight/lock",
    { save, ...j, rationale, ...(reopened_by ? { reopened_by } : {}) });
/** Warm the engine for a chapter in the background; errors do not matter to the player. */
export const warm = (chapter: number) => call<{ seconds: number }>("api/wyrmsight/warm", { chapter }).catch(() => null);
export const replay = (save: unknown, force_regrade = false) =>
  call<ReplayOut>("api/wyrmsight/replay", { save, force_regrade });
export const preview = (save: SaveGame, puzzle: string, candidate: Record<string, unknown>) =>
  call<Preview>("api/wyrmsight/preview", { save, puzzle, candidate });
export const stepAttribution = (save: SaveGame, puzzle: string, candidate: Record<string, unknown>) =>
  call<StepAttribution>("api/wyrmsight/attribution", { save, puzzle, candidate });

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
const LESSONS_KEY = "wyrmsight.lessons.v1";

/** Chapter lessons already read, beside the save like the Prologue's progress (a lesson is not a decision). */
export function loadLessonsRead(): Set<string> {
  try {
    const v = JSON.parse(localStorage.getItem(LESSONS_KEY) ?? "[]");
    return new Set(Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
  } catch {
    return new Set();
  }
}

export function storeLessonsRead(read: Set<string>): void {
  localStorage.setItem(LESSONS_KEY, JSON.stringify([...read]));
}

export function clearLessonsRead(): void {
  localStorage.removeItem(LESSONS_KEY);
}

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

/** Where a returning player left off, for the landing page's Continue card (Chapter 1 UX item 1). The landing page
 * reads this key itself, so it need not load the game's code: keep the key and shape in step with App.tsx. */
export const CONTINUE_KEY = "wyrmsight.continue.v1";
export interface ContinueNote { where: string }

export function storeContinue(note: ContinueNote | null): void {
  try {
    if (note) localStorage.setItem(CONTINUE_KEY, JSON.stringify(note));
    else localStorage.removeItem(CONTINUE_KEY);
  } catch {
    /* ignore */
  }
}

/** A breed's codex page: the simulator's figures for its glow (Chapter 1 UX item 5). */
export interface CodexPage {
  id: string; kind: string; name: string; note: string; assumption: string;
  figures: null | {
    temperature_k: number; emissivity: number; area_m2: number | null; peak_um: number;
    bands: { name: string; lambda_min_um: number; lambda_max_um: number; share: number }[]; richest_band: string;
  };
}
export const fetchCodex = (id: string) => call<CodexPage>(`api/wyrmsight/codex/${encodeURIComponent(id)}`);
/** The design ledger written up as a short trade study, in Markdown (Chapter 1 UX item 6). */
export const exportTradeStudy = (save: SaveGame) =>
  call<{ format: string; filename: string; text: string }>("api/wyrmsight/export/trade-study", { save });
