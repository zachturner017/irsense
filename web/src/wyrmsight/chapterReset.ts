// What Menu > Restart Chapter N does to a save (pure, so it is unit-tested in chapterReset.test.ts).
import type { Campaign, SaveGame } from "./api";

export type Chapter = Campaign["chapters"][number];

export interface ChapterReset {
  /** the save with the chapter undone, at the chapter's first puzzle */
  save: SaveGame;
  /** lesson ids of this chapter, to be marked unread again */
  lessons: string[];
  /** locked decisions removed that belong to this chapter */
  removed: number;
  /** locked decisions removed that belong to other chapters (they came after this chapter's first lock) */
  later: number;
  /** open change requests removed */
  requests: number;
}

/** What restarting chapter ``ch`` does to ``save``. The ledger keeps every entry before the chapter's first lock (a
 * prefix of a valid ledger is still valid: supersedes only point back); change requests go when their Proving's
 * lock is gone or their Proving is in this chapter. A side quest's decisions stand apart, so only they go: the entries left
 * are renumbered, since a ledger counts its entries 0, 1, ... */
export function resetChapter(save: SaveGame, ch: Chapter): ChapterReset {
  const ids = new Set(ch.puzzles.map((p) => p.id));
  const mine = save.ledger.filter((e) => ids.has(e.puzzle));
  if (ch.quest_after) {
    const left = save.ledger.filter((e) => !ids.has(e.puzzle));
    const seq = new Map(left.map((e, i) => [e.seq, i]));
    return {
      save: { ...save, position: { chapter: ch.number, puzzle: ch.puzzles[0].id, state: "brief", ...(save.position.parked ? { parked: save.position.parked } : {}) },
        ledger: left.map((e, i) => ({ ...e, seq: i, ...(e.supersedes != null ? { supersedes: seq.get(e.supersedes)! } : {}) })) },
      lessons: ch.sequence.filter((x) => x.kind === "lesson").map((x) => x.id), removed: mine.length, later: 0, requests: 0,
    };
  }
  const first = mine.find((e) => !e.reopened_by) ?? mine[0];
  const cut = first ? first.seq : Infinity;
  const ledger = save.ledger.filter((e) => e.seq < cut);
  const gone = save.ledger.filter((e) => e.seq >= cut);
  const kept = new Set(ledger.map((e) => e.puzzle));
  const pending = save.pending_requests.filter((q) => !ids.has(q.proving) && kept.has(q.proving));
  const start = ch.puzzles[0]?.id ?? save.position.puzzle;
  return {
    save: { ...save, ledger, pending_requests: pending, position: { chapter: ch.number, puzzle: start, state: "brief" } },
    lessons: ch.sequence.filter((x) => x.kind === "lesson").map((x) => x.id),
    removed: gone.filter((e) => ids.has(e.puzzle)).length,
    later: gone.filter((e) => !ids.has(e.puzzle)).length,
    requests: save.pending_requests.length - pending.length,
  };
}
