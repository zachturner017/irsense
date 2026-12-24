// Side quests (PLAN.md, "Wyrmsight side quest: The High Aeries"): optional chapters off the main order, each opened by one
// of the main campaign's Provings and flying an instrument of its own. Pure functions (unit-tested in sideQuest.test.ts):
// how a chapter is named, and what moving between a side quest and the main campaign does to the save.
import type { Campaign, SaveGame } from "./api";
import type { Draft } from "./state";

type Chapter = Campaign["chapters"][number];

export const isQuest = (c: Pick<Chapter, "quest_after">): boolean => !!c.quest_after;
export const mainChapters = (c: Campaign): Chapter[] => c.chapters.filter((x) => !isQuest(x));
export const sideQuests = (c: Campaign): Chapter[] => c.chapters.filter(isQuest);

/** "Chapter 2", or "Side quest": a side quest's number is only an id, never shown. */
export const chapterWord = (c: Chapter): string => (isQuest(c) ? "Side quest" : `Chapter ${c.number}`);
export const chapterShort = (c: Chapter): string => (isQuest(c) ? "Quest" : `Ch ${c.number}`);
/** How a button names it: "Chapter 2", or the quest's own title. */
export const chapterName = (c: Chapter): string => (isQuest(c) ? c.title : `Chapter ${c.number}`);

const locked = (save: SaveGame) => new Set(save.ledger.map((e) => e.puzzle));

/** The first puzzle not locked yet: the main campaign's, or the quest's; null when all are locked. */
export function nextPuzzle(campaign: Campaign, save: SaveGame, quest: Chapter | null): { chapter: number; puzzle: string } | null {
  const done = locked(save);
  for (const c of quest ? [quest] : mainChapters(campaign)) {
    if (c.prologue) continue;
    const p = c.puzzles.find((x) => x.graded && !done.has(x.id));
    if (p) return { chapter: c.number, puzzle: p.id };
  }
  return null;
}

/** Whether the player may start the quest: its opening Proving is locked. */
export const questOpen = (quest: Chapter, save: SaveGame): boolean => !!quest.quest_after && locked(save).has(quest.quest_after);

/** Go to a quest (or, with null, back to the main campaign). The puzzle left mid-way is parked in the save, and picked
 * up again on coming back to it. */
export function travel(campaign: Campaign, save: SaveGame, quest: Chapter | null): SaveGame {
  const to = nextPuzzle(campaign, save, quest);
  if (quest && !to) return save;                                // nothing left to do there
  const { draft, parked } = save.position;
  const last = mainChapters(campaign).slice(-1)[0]?.number;
  const back = to && parked?.puzzle === to.puzzle ? parked : undefined;
  const keep: Draft | undefined = draft ?? (back ? undefined : parked);
  return { ...save, position: { chapter: to?.chapter ?? last, puzzle: to?.puzzle ?? null, state: to ? "brief" : "lock",
    ...(back ? { draft: back } : {}), ...(keep ? { parked: keep } : {}) } };
}

/** The save after a lock: the server moves the position on and keeps no drafts, so the parked puzzle is carried over, and
 * resumed when that is where the player goes next (a finished side quest hands back to the main campaign). */
export function carryParked(before: SaveGame, after: SaveGame): SaveGame {
  const parked = before.position.parked;
  if (!parked) return after;
  return { ...after, position: { ...after.position, ...(parked.puzzle === after.position.puzzle ? { draft: parked } : { parked }) } };
}
