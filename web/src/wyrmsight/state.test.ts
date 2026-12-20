// Run: node --experimental-strip-types src/wyrmsight/state.test.ts   (no test framework needed)
import assert from "node:assert/strict";
import { initial, parseNumber, percentToFraction, predictionFits, reduce, toDraft, type Event, type LoopState } from "./state.ts";
import { calc } from "./calc.ts";
import { parsePrologue } from "./api.ts";

const run = (s: LoopState, ...es: Event[]) => es.reduce(reduce, s);
let n = 0;
function t(name: string, f: () => void) {
  f();
  n++;
  console.log(`ok ${n} ${name}`);
}

t("predict is mandatory before design", () => {
  let s = run(initial("p"), { type: "toPredict" }, { type: "commitPrediction" });
  assert.equal(s.phase, "predict");
  s = run(s, { type: "predict", value: "LWIR" }, { type: "reason", id: "r" }, { type: "commitPrediction" });
  assert.equal(s.phase, "design");
});

t("prediction frozen once design starts", () => {
  const s = run(initial("p"), { type: "toPredict" }, { type: "predict", value: "A" }, { type: "reason", id: "r" }, { type: "commitPrediction" }, { type: "predict", value: "B" });
  assert.equal(s.prediction, "A");
});

t("fail returns to design with the slate kept; pass can lock", () => {
  let s = run(initial("p"), { type: "toPredict" }, { type: "predict", value: "A" }, { type: "reason", id: "r" }, { type: "commitPrediction" },
    { type: "answer", id: "x", text: "5" }, { type: "testfire" }, { type: "verdict", verdict: { passed: false } });
  assert.equal(s.phase, "debrief");
  assert.equal(run(s, { type: "lock" }).phase, "debrief");          // a failed design cannot be locked
  s = run(s, { type: "revise" });
  assert.equal(s.phase, "design");
  assert.equal(s.answers.x, "5");
  s = run(s, { type: "testfire" }, { type: "verdict", verdict: { passed: true } }, { type: "revise" });
  assert.equal(s.phase, "debrief");                                   // a pass is not revised
  s = run(s, { type: "lock" }, { type: "locked" });
  assert.equal(s.phase, "done");
});

t("errors return to the phase that made the call", () => {
  let s = run(initial("p"), { type: "toPredict" }, { type: "predict", value: "A" }, { type: "reason", id: "r" }, { type: "commitPrediction" }, { type: "testfire" },
    { type: "error", message: "boom" });
  assert.equal(s.phase, "design");
  assert.equal(s.error, "boom");
  s = run(s, { type: "testfire" }, { type: "verdict", verdict: { passed: true } }, { type: "lock" }, { type: "error", message: "x" });
  assert.equal(s.phase, "debrief");
});

t("hints count up to the number of tiers", () => {
  const s = run(initial("p"), { type: "toPredict" }, { type: "predict", value: "A" }, { type: "reason", id: "r" }, { type: "commitPrediction" },
    { type: "hint", max: 3 }, { type: "hint", max: 3 }, { type: "hint", max: 3 }, { type: "hint", max: 3 });
  assert.equal(s.hintsShown, 3);
  assert.equal(run(initial("p"), { type: "hint", max: 3 }).hintsShown, 0);   // not before design
});

t("events out of order are ignored", () => {
  const s0 = initial("p");
  for (const e of [{ type: "testfire" }, { type: "lock" }, { type: "locked" }, { type: "revise" }, { type: "answer", id: "a", text: "1" }] as Event[])
    assert.deepEqual(reduce(s0, e), s0);
});

t("percent parsing", () => {
  assert.equal(percentToFraction("1.5"), 0.015);
  assert.equal(percentToFraction(" 26,7 "), 0.267);
  assert.equal(percentToFraction("2e1"), 0.2);
  for (const bad of ["", "abc", "1.2.3", "5%", "Infinity"]) assert.equal(percentToFraction(bad), null);
});

t("slate calculator", () => {
  assert.equal(calc("1 + 2*3"), 7);
  assert.equal(calc("2^3^2"), 512);
  assert.equal(calc("-(2+3)*2"), -10);
  assert.ok(Math.abs(calc("2897.8/305") - 9.5009) < 1e-3);
  assert.ok(Math.abs(calc("sigma*305^4/pi") - 156.19) < 0.01);
  assert.equal(calc("sqrt(16)+ln(e)"), 5);
  for (const bad of ["", "1+", "foo", "2*(3", "1 2", "alert(1)"]) assert.throws(() => calc(bad));
});


t("asking for the working after a miss charges the whole ladder", () => {
  let s = run(initial("p"), { type: "toPredict" }, { type: "predict", value: "x" }, { type: "reason", id: "r" }, { type: "commitPrediction" },
    { type: "hint", max: 4 }, { type: "testfire" }, { type: "verdict", verdict: { passed: false } });
  s = run(s, { type: "showWorking", max: 4 });
  assert.equal(s.phase, "testfire");
  assert.equal(s.hintsShown, 4);
  assert.equal(s.workingShown, true);
  s = run(s, { type: "verdict", verdict: { passed: false } }, { type: "revise" });
  assert.equal(s.phase, "design");
  assert.equal(s.hintsShown, 4);
  // not after a pass
  const p = run(initial("p"), { type: "toPredict" }, { type: "predict", value: "x" }, { type: "reason", id: "r" }, { type: "commitPrediction" },
    { type: "testfire" }, { type: "verdict", verdict: { passed: true } }, { type: "showWorking", max: 4 });
  assert.equal(p.phase, "debrief");
  assert.equal(p.hintsShown, 0);
});

t("prologue progress parses defensively", () => {
  assert.deepEqual(parsePrologue(null, 3), { step: 0, done: false });
  assert.deepEqual(parsePrologue('{"step":2,"done":true}', 3), { step: 2, done: true });
  assert.deepEqual(parsePrologue('{"step":9}', 3), { step: 2, done: false });        // clamped to the last step
  assert.deepEqual(parsePrologue('{"step":-1,"done":"yes"}', 3), { step: 0, done: false });
  assert.deepEqual(parsePrologue("not json", 3), { step: 0, done: false });
});
t("the design is set only while designing, and a reopen starts pre-filled", () => {
  let s = run(initial("p", { band: "MWIR" }), { type: "set", id: "band", value: "LWIR" });
  assert.equal(s.candidate.band, "MWIR");                                       // not in brief
  s = run(s, { type: "toPredict" }, { type: "predict", value: "x" }, { type: "reason", id: "r" }, { type: "commitPrediction" },
    { type: "set", id: "band", value: "LWIR" });
  assert.equal(s.candidate.band, "LWIR");
  s = run(s, { type: "testfire" }, { type: "set", id: "band", value: "MWIR" });
  assert.equal(s.candidate.band, "LWIR");                                       // frozen while test-firing
  s = run(s, { type: "verdict", verdict: { passed: false } }, { type: "revise" });
  assert.equal(s.candidate.band, "LWIR");                                       // kept for the revision
  assert.deepEqual(run(s, { type: "start", puzzle: "q" }).candidate, {});
});

t("plain numbers parse defensively", () => {
  assert.equal(parseNumber("6.5"), 6.5);
  assert.equal(parseNumber(" 17,25 "), 17.25);
  assert.equal(parseNumber("6h"), null);
  assert.equal(parseNumber(""), null);
});
t("a reload resumes the puzzle in progress", () => {
  const mid = run(initial("p", { band: "MWIR" }), { type: "toPredict" }, { type: "predict", value: "x" }, { type: "reason", id: "r" }, { type: "commitPrediction" },
    { type: "answer", id: "a", text: "1.5" }, { type: "hint", max: 4 }, { type: "set", id: "band", value: "LWIR" },
    { type: "testfire" });
  const back = run(initial("p", { band: "MWIR" }), { type: "resume", draft: JSON.parse(JSON.stringify(toDraft(mid))) });
  assert.equal(back.phase, "design");                    // a test-fire in flight is not resumed: fire again
  assert.equal(back.prediction, "x");
  assert.deepEqual(back.answers, { a: "1.5" });
  assert.equal(back.candidate.band, "LWIR");
  assert.equal(back.hintsShown, 1);
  // an uncommitted prediction resumes at predict; another puzzle's draft is ignored
  const pre = run(initial("p"), { type: "toPredict" }, { type: "predict", value: "x" });
  assert.equal(run(initial("p"), { type: "resume", draft: toDraft(pre) }).phase, "predict");
  assert.equal(run(initial("q"), { type: "resume", draft: toDraft(mid) }).phase, "brief");
});
t("a prediction needs a reason before it commits (UX item 2)", () => {
  let s = run(initial("p"), { type: "toPredict" }, { type: "predict", value: "A" }, { type: "commitPrediction" });
  assert.equal(s.phase, "predict");
  s = run(s, { type: "reason", text: "   " }, { type: "commitPrediction" });
  assert.equal(s.phase, "predict");                      // blank words are no reason
  s = run(s, { type: "reason", text: "warm things glow long" }, { type: "commitPrediction" });
  assert.equal(s.phase, "design");
  assert.deepEqual(s.reason, { id: null, text: "warm things glow long" });
  s = run(s, { type: "reason", id: "x" });
  assert.equal(s.reason.id, null);                       // frozen with the prediction
  const back = run(initial("p"), { type: "resume", draft: JSON.parse(JSON.stringify(toDraft(s))) });
  assert.deepEqual(back.reason, s.reason);
});
t("predict: none goes straight to the design and resumes there", () => {
  const s = run(initial("p"), { type: "toPredict", none: true });
  assert.equal(s.phase, "design");
  assert.equal(s.prediction, null);
  assert.equal(run(initial("p"), { type: "resume", draft: toDraft(s), none: true }).phase, "design");
});
t("a saved prediction the puzzle no longer offers is dropped on resume (ch2-p1 once asked yes/no)", () => {
  const spec = { kind: "choice", choices: ["MWIR", "LWIR"], reasons: [{ id: "same-everywhere" }] };
  // Zach's save: "no" committed with his own words when ch2-p1 still asked yes/no, then the puzzle changed
  const old = run(initial("p", { band: "MWIR" }), { type: "toPredict" }, { type: "predict", value: "no" },
    { type: "reason", text: "less of the band" }, { type: "commitPrediction" }, { type: "set", id: "band", value: "MWIR" });
  assert.equal(old.phase, "design");
  const back = run(initial("p", { band: "MWIR" }), { type: "resume", draft: JSON.parse(JSON.stringify(toDraft(old))), predict: spec });
  assert.equal(back.phase, "predict");                   // predict again before test-fire, instead of a judge error
  assert.equal(back.prediction, null);
  assert.deepEqual(back.reason, { id: null, text: "" });
  assert.equal(back.candidate.band, "MWIR");             // the design is kept
  // a prediction that still fits resumes as before
  const ok = run(initial("p"), { type: "toPredict" }, { type: "predict", value: "LWIR" }, { type: "reason", id: "same-everywhere" }, { type: "commitPrediction" });
  const okBack = run(initial("p"), { type: "resume", draft: toDraft(ok), predict: spec });
  assert.equal(okBack.phase, "design");
  assert.equal(okBack.prediction, "LWIR");
  assert.equal(okBack.reason.id, "same-everywhere");
  // a reason id the puzzle no longer lists is dropped; with no reason left, the pick is kept and a reason asked for
  // (when the save knows its question and the question is unchanged)
  const asked = run(initial("p"), { type: "toPredict" }, { type: "predict", value: "LWIR" }, { type: "reason", id: "same-everywhere" },
    { type: "commitPrediction", prompt: "Which reaches further?" });
  const gone = run(initial("p"), { type: "resume", draft: toDraft(asked),
    predict: { ...spec, prompt: "Which reaches further?", reasons: [{ id: "other" }] } });
  assert.equal(gone.phase, "predict");
  assert.equal(gone.prediction, "LWIR");
  assert.equal(gone.reason.id, null);
  // number predictions must still be finite numbers
  assert.equal(predictionFits("no", { kind: "number", choices: null }), false);
  assert.equal(predictionFits(4.5, { kind: "number", choices: null }), true);
  assert.equal(predictionFits("up", { kind: "direction", choices: ["up", "down"] }), true);
});
t("a pick whose question was reworded is dropped, even when the choices are the same (ch2-p1, PLAN.md W62)", () => {
  const frost = "Which glow-colour will reach further in the dry, cold Frostmarch?";
  const south = "Which glow-colour will reach further in the warm, wet Steaming South?";
  const now = { kind: "choice", choices: ["MWIR", "LWIR"], prompt: south,
    reasons: [{ id: "wet-air-drinks-far-glow" }, { id: "frost-winner-everywhere" }, { id: "warm-place-far-glow" }] };
  // the save remembers the question it answered
  const s = run(initial("p", { band: "MWIR" }), { type: "toPredict" }, { type: "predict", value: "LWIR" },
    { type: "reason", text: "dry air" }, { type: "commitPrediction", prompt: frost });
  const d = JSON.parse(JSON.stringify(toDraft(s)));
  assert.equal(d.predictPrompt, frost);
  const back = run(initial("p", { band: "MWIR" }), { type: "resume", draft: d, predict: now });
  assert.equal(back.phase, "predict");
  assert.equal(back.prediction, null);
  assert.deepEqual(back.reason, { id: null, text: "" });
  assert.equal(back.candidate.band, "MWIR");
  // the same question resumes as before, and keeps remembering it
  const same = run(initial("p"), { type: "resume", draft: { ...d, predictPrompt: south }, predict: now });
  assert.equal(same.phase, "design");
  assert.equal(same.prediction, "LWIR");
  assert.equal(toDraft(same).predictPrompt, south);
  // a save from before the question was kept: an old reason id that is gone means the question changed
  const legacy = { puzzle: "p", phase: "design" as const, prediction: "LWIR", reason: { id: "wet-air-far-glow", text: "" },
    answers: {}, candidate: { band: "MWIR" }, hintsShown: 0, workingShown: false };
  const old = run(initial("p"), { type: "resume", draft: legacy, predict: now });
  assert.equal(old.phase, "predict");
  assert.equal(old.prediction, null);
  // an older save with a reason the puzzle still lists resumes as before
  const kept = run(initial("p"), { type: "resume", draft: { ...legacy, reason: { id: "frost-winner-everywhere", text: "" } }, predict: now });
  assert.equal(kept.phase, "design");
  assert.equal(kept.prediction, "LWIR");
});
console.log(`${n} tests passed`);
