// Run: node --experimental-strip-types src/wyrmsight/chapterReset.test.ts   (no test framework needed)
import assert from "node:assert/strict";
import type { LedgerEntry, SaveGame } from "./api.ts";
import { resetChapter, type Chapter } from "./chapterReset.ts";

let n = 0;
function t(name: string, f: () => void) {
  f();
  n++;
  console.log(`ok ${n} ${name}`);
}

const chapter = (number: number, ids: string[], lessons: string[] = []): Chapter => ({
  id: `ch${number}`, number, title: `Chapter ${number}`, beat: "", proving: ids[ids.length - 1], prologue: false,
  puzzles: ids.map((id) => ({ id } as Chapter["puzzles"][number])),
  sequence: [...lessons.map((id) => ({ kind: "lesson" as const, id, title: id })), ...ids.map((id) => ({ kind: "puzzle" as const, id, title: id }))],
});
const ch1 = chapter(1, ["a1", "a2", "a-proving"], ["ch1-l1"]);
const ch2 = chapter(2, ["b1", "b2", "b-proving"], ["ch2-l1", "ch2-l2"]);
const entry = (seq: number, puzzle: string, extra: Partial<LedgerEntry> = {}): LedgerEntry => ({
  seq, puzzle, page: "imager", design: {}, diff: {}, rationale: "", prediction: null, result: null, hints_used: 0, ...extra,
});
const save = (ledger: LedgerEntry[], pending: SaveGame["pending_requests"] = []): SaveGame => ({
  format: "wyrmsight-save/1", campaign: { id: "c", version: "1", content_hash: "h" }, engine: {}, player: { lens: "real" },
  position: { chapter: 2, puzzle: "b-proving", state: "design", draft: { puzzle: "b-proving" } as never },
  pending_requests: pending, ledger,
});

t("restarting the current chapter keeps earlier chapters and goes to its first puzzle", () => {
  const s = save([entry(0, "a1"), entry(1, "a2"), entry(2, "a-proving"), entry(3, "b1"), entry(4, "b2")]);
  const r = resetChapter(s, ch2);
  assert.deepEqual(r.save.ledger.map((e) => e.puzzle), ["a1", "a2", "a-proving"]);
  assert.deepEqual(r.save.position, { chapter: 2, puzzle: "b1", state: "brief" });   // the draft goes too
  assert.deepEqual(r.lessons, ["ch2-l1", "ch2-l2"]);
  assert.equal(r.removed, 2);
  assert.equal(r.later, 0);
  assert.equal(r.save.player.lens, "real");
  assert.equal(s.ledger.length, 5);                                                  // the input is not changed
});

t("a chapter with nothing locked keeps the ledger whole", () => {
  const r = resetChapter(save([entry(0, "a1"), entry(1, "a2"), entry(2, "a-proving")]), ch2);
  assert.equal(r.save.ledger.length, 3);
  assert.equal(r.removed, 0);
});

t("a decision this chapter's Proving reopened in an earlier chapter goes, the first lock sets the cut", () => {
  const s = save([entry(0, "a1"), entry(1, "a-proving"), entry(2, "b1"), entry(3, "b-proving"),
    entry(4, "a1", { supersedes: 0, reopened_by: "req-b" })]);
  const r = resetChapter(s, ch2);
  assert.deepEqual(r.save.ledger.map((e) => e.seq), [0, 1]);
  assert.equal(r.removed, 2);
  assert.equal(r.later, 1);
});

t("change requests go with their Proving; others stay", () => {
  const reqA = { id: "req-a", proving: "a-proving", reopens: ["a1"], offer_reference: null };
  const reqB = { id: "req-b", proving: "b-proving", reopens: ["a1"], offer_reference: null };
  const r = resetChapter(save([entry(0, "a1"), entry(1, "a-proving"), entry(2, "b1"), entry(3, "b-proving")], [reqA, reqB]), ch2);
  assert.deepEqual(r.save.pending_requests.map((q) => q.id), ["req-a"]);
  assert.equal(r.requests, 1);
});

t("restarting an earlier chapter also removes what came after it, and says so", () => {
  const r = resetChapter(save([entry(0, "a1"), entry(1, "a-proving"), entry(2, "b1")]), ch1);
  assert.equal(r.save.ledger.length, 0);
  assert.equal(r.removed, 2);
  assert.equal(r.later, 1);
  assert.equal(r.save.position.puzzle, "a1");
});

t("restarting a side quest removes only its own decisions, and renumbers the rest", () => {
  const quest: Chapter = { ...chapter(101, ["q1", "q-proving"], ["q-l1"]), quest_after: "a-proving" };
  const req = { id: "req-b", proving: "b-proving", reopens: ["a1"], offer_reference: null };
  const s = save([entry(0, "a1"), entry(1, "a-proving"), entry(2, "q1"), entry(3, "b1"), entry(4, "q-proving"), entry(5, "b-proving"),
    entry(6, "b1", { supersedes: 3, reopened_by: "req-b" })], [req]);
  const r = resetChapter(s, quest);
  assert.deepEqual(r.save.ledger.map((e) => [e.seq, e.puzzle, e.supersedes ?? null]),
    [[0, "a1", null], [1, "a-proving", null], [2, "b1", null], [3, "b-proving", null], [4, "b1", 2]]);
  assert.deepEqual([r.removed, r.later, r.requests, r.save.pending_requests.length], [2, 0, 0, 1]);
  assert.equal(r.save.position.puzzle, "q1");
  assert.deepEqual(r.lessons, ["q-l1"]);
});

console.log(`${n} passed`);
