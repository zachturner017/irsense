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
  gradeable: boolean;
}

export interface Campaign {
  id: string;
  version: string;
  title: string;
  content_hash: string;
  chapters: { id: string; number: number; title: string; beat: string; proving: string; puzzles: PuzzleSummary[] }[];
  mentors: Record<string, { name: string; role: string }>;
  new_save: SaveGame;
}

export interface AnswerSpec {
  id: string;
  kind: string;
  metric: string;
  prompt: string;
  unit: string | null;
  tolerance: { rel?: number; abs?: number };
}

export interface Puzzle extends PuzzleSummary {
  brief: string;
  predict: { kind: string; prompt: string; choices: string[] | null; unit: string | null };
  answer: AnswerSpec[];
  steps: string[];
  hints: string[];
  locks: string[];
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
  debrief: { misconceptions: { id: string; text: string }[]; explain: string[] };
}

export interface Judging {
  puzzle: string;
  answers: Record<string, number>;
  prediction: unknown;
  hints_used: number;
  candidate?: Record<string, unknown>;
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
