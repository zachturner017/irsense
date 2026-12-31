// Run: node --experimental-strip-types src/wyrmsight/sideQuest.test.ts   (no test framework needed)
import assert from "node:assert/strict";
import type { Campaign, LedgerEntry, SaveGame } from "./api.ts";
import { carryParked, chapterName, chapterShort, chapterWord, mainChapters, nextPuzzle, questOpen, sideQuests, travel } from "./sideQuest.ts";

let n = 0;
function t(name: string, f: () => void) {
  f();
  n++;
  console.log(`ok ${n} ${name}`);
}

type Chapter = Campaign["chapters"][number];
const chapter = (number: number, title: string, ids: string[], quest_after: string | null = null): Chapter => ({
  id: `c${number}`, number, title, beat: "", proving: ids[ids.length - 1], prologue: false, quest_after,
  puzzles: ids.map((id) => ({ id, graded: true } as Chapter["puzzles"][number])), sequence: [],
} as Chapter);
const ch1 = chapter(1, "One", ["a1", "a-proving"]);
const ch2 = chapter(2, "Two", ["b1", "b-proving"]);
const quest = chapter(101, "The Heights", ["q1", "q-proving"], "a-proving");
const campaign = { chapters: [ch1, ch2, quest] } as unknown as Campaign;
const save = (locked: string[], position: Partial<SaveGame["position"]> = {}): SaveGame => ({
  format: "wyrmsight-save/1", campaign: { id: "c", version: "1", content_hash: "h" }, engine: {}, player: { lens: "real" },
  position: { chapter: 1, puzzle: "a1", state: "brief", ...position }, pending_requests: [],
  ledger: locked.map((puzzle, seq) => ({ seq, puzzle }) as LedgerEntry),
});
const draft = (puzzle: string) => ({ puzzle }) as never;

t("a side quest is named by its title, never by its number", () => {
  assert.deepEqual(mainChapters(campaign).map((c) => c.number), [1, 2]);
  assert.deepEqual(sideQuests(campaign), [quest]);
  assert.equal(chapterWord(quest) + chapterShort(quest) + chapterName(quest), "Side questQuestThe Heights");
  assert.equal(chapterWord(ch2) + chapterShort(ch2) + chapterName(ch2), "Chapter 2Ch 2Chapter 2");
});

t("it opens when its Proving is locked", () => {
  assert.equal(questOpen(quest, save(["a1"])), false);
  assert.equal(questOpen(quest, save(["a1", "a-proving"])), true);
});

t("the main campaign's next puzzle skips side quests, and a quest's skips the main campaign", () => {
  assert.deepEqual(nextPuzzle(campaign, save(["a1", "a-proving"]), null), { chapter: 2, puzzle: "b1" });
  assert.deepEqual(nextPuzzle(campaign, save(["a1", "a-proving", "q1"]), quest), { chapter: 101, puzzle: "q-proving" });
  assert.equal(nextPuzzle(campaign, save(["a1", "a-proving", "b1", "b-proving"]), null), null);
});

t("going to a quest parks the puzzle left mid-way, and coming back resumes it", () => {
  const s = save(["a1", "a-proving"], { chapter: 2, puzzle: "b1", draft: draft("b1") });
  const there = travel(campaign, s, quest);
  assert.deepEqual(there.position, { chapter: 101, puzzle: "q1", state: "brief", parked: draft("b1") });
  const back = travel(campaign, there, null);
  assert.deepEqual(back.position, { chapter: 2, puzzle: "b1", state: "brief", draft: draft("b1") });
});

t("a quest left mid-way is parked too: the two drafts swap", () => {
  const s = save(["a1", "a-proving"], { chapter: 101, puzzle: "q1", draft: draft("q1"), parked: draft("b1") });
  const back = travel(campaign, s, null);
  assert.deepEqual([back.position.draft, back.position.parked], [draft("b1"), draft("q1")]);
  const again = travel(campaign, back, quest);
  assert.deepEqual([again.position.draft, again.position.parked], [draft("q1"), draft("b1")]);
});

t("a finished quest leads nowhere, and a finished main campaign is left standing at its end", () => {
  const done = save(["a1", "a-proving", "q1", "q-proving"]);
  assert.equal(travel(campaign, done, quest), done);
  const end = travel(campaign, save(["a1", "a-proving", "b1", "b-proving"], { chapter: 101, puzzle: "q1" }), null);
  assert.deepEqual(end.position, { chapter: 2, puzzle: null, state: "lock" });
});

t("a lock keeps the parked puzzle, and resumes it when that is where the player goes next", () => {
  const before = save(["a1", "a-proving"], { chapter: 101, puzzle: "q1", parked: draft("b1") });
  const on = carryParked(before, save(["a1", "a-proving", "q1"], { chapter: 101, puzzle: "q-proving" }));
  assert.deepEqual(on.position.parked, draft("b1"));
  const home = carryParked(on, save(["a1", "a-proving", "q1", "q-proving"], { chapter: 2, puzzle: "b1" }));
  assert.deepEqual([home.position.draft, home.position.parked], [draft("b1"), undefined]);
});

console.log(`${n} passed`);
