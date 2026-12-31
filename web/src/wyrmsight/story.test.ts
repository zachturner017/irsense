// Run: node --experimental-strip-types src/wyrmsight/story.test.ts   (no test framework needed)
import assert from "node:assert/strict";
import type { Campaign, SaveGame } from "./api.ts";
import { mainDone, nextStory, parseStory, storyOpen } from "./story.ts";

let n = 0;
function t(name: string, f: () => void) {
  f();
  n++;
  console.log(`ok ${n} ${name}`);
}
const ch = (number: number, ids: string[], quest_after: string | null = null) => ({ id: `c${number}`, number, title: "", beat: "",
  proving: ids[ids.length - 1], prologue: false, quest_after, sequence: [], puzzles: ids.map((id) => ({ id, graded: true })) });
const campaign = { chapters: [ch(1, ["a", "b"]), ch(101, ["q"], "b")],
  story_chapters: [{ id: "s5", number: 5 }, { id: "s6", number: 6 }] } as unknown as Campaign;
const save = (locked: string[], pending: unknown[] = []) => ({ ledger: locked.map((puzzle) => ({ puzzle })), pending_requests: pending,
  position: {} }) as unknown as SaveGame;

t("the story waits for every main puzzle and any open change request, but not for a side quest", () => {
  assert.equal(mainDone(campaign, save(["a"])), false);
  assert.equal(mainDone(campaign, save(["a", "b"], [{}])), false);
  assert.equal(mainDone(campaign, save(["a", "b"])), true);
});
t("story chapters open one after another", () => {
  const s = save(["a", "b"]);
  assert.equal(storyOpen(campaign, s, { read: [], scene: 0 }, "s5"), true);
  assert.equal(storyOpen(campaign, s, { read: [], scene: 0 }, "s6"), false);
  assert.equal(storyOpen(campaign, s, { read: ["s5"], scene: 0 }, "s6"), true);
  assert.equal(storyOpen(campaign, save(["a"]), { read: ["s5"], scene: 0 }, "s6"), false);
  assert.equal(nextStory(campaign, { read: ["s5"], scene: 0 })?.id, "s6");
  assert.equal(nextStory(campaign, { read: ["s5", "s6"], scene: 0 }), null);
});
t("unreadable progress starts again", () => {
  for (const raw of [null, "{", "5", '{"read":3,"scene":-1}']) assert.deepEqual(parseStory(raw), { read: [], scene: 0 });
  assert.deepEqual(parseStory('{"read":["s5",1],"scene":2}'), { read: ["s5"], scene: 2 });
});
