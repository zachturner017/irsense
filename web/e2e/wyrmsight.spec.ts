import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// Wyrmsight slice-one MVP: puzzle 1.1 end to end against the real server, offline.
const external: string[] = [];
const errors: string[] = [];

test.beforeEach(async ({ page }) => {
  external.length = 0;
  errors.length = 0;
  await page.context().route("**/*", (route) => {
    const u = new URL(route.request().url());
    if (u.hostname === "127.0.0.1" || u.hostname === "localhost" || u.protocol === "data:" || u.protocol === "blob:") return route.continue();
    external.push(route.request().url());
    return route.abort();
  });
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    // the server's 422 for a refused request is expected in no test here, so any console error fails
    if (m.type() === "error") errors.push(m.text());
  });
});

test.afterEach(() => {
  expect(external, "requests to non-local hosts").toEqual([]);
  expect(errors, "page errors").toEqual([]);
});

/** A new player who has finished the Prologue, at puzzle 1.1. */
async function fresh(page: Page) {
  await page.goto("/?view=wyrmsight");
  await page.evaluate(() => {
    localStorage.clear();
    localStorage.setItem("wyrmsight.prologue.v1", JSON.stringify({ step: 2, done: true }));
  });
  await page.reload();
  await expect(page.getByTestId("ws-brief")).toContainText("305 K");
}

/** "What makes you think so?": the first offered reason, or a line of one's own where none is offered (UX item 2). */
async function giveReason(page: Page) {
  const offered = page.locator('[data-testid^="ws-reason-"][type="radio"]');
  if (await offered.count()) await offered.first().check();
  else await page.getByTestId("ws-reason-own").fill("A hunch from the story.");
}

/** A brand-new player: the game opens on the Prologue. */
async function newcomer(page: Page) {
  await page.goto("/?view=wyrmsight");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await expect(page.getByTestId("ws-prologue")).toBeVisible();
}

/** Let every arrival animation finish, so a check reads the page as it settles (axe's contrast check would otherwise
 * read a line still fading in as too faint). */
async function settle(page: Page) {
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running"), null, { timeout: 10_000 });
}

async function axe(page: Page) {
  await settle(page);
  const res = await new AxeBuilder({ page }).withTags(AXE).analyze();
  expect(res.violations.map((v) => `${v.id}: ${v.nodes[0]?.target?.join(" ")}`)).toEqual([]);
}

const AXE = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

test("puzzle 1.1: predict, miss, revise, pass, lock, resume after reload", async ({ page }) => {
  await fresh(page);
  await expect(page.getByTestId("ws-position")).toContainText("Can Heat Be Seen?");
  await page.getByTestId("ws-to-predict").click();
  await expect(page.getByTestId("ws-predict-note")).toContainText("The table opens once you commit.");
  await expect(page.getByTestId("ws-commit")).toBeDisabled();
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-predict")).toContainText("Far Glow 8–12 µm"); // the prediction is frozen
  await expect(page.getByLabel("Far Glow 8–12 µm")).toHaveCount(0);

  await expect(page.getByTestId("ws-board")).toContainText("The guild's slate");   // art U4: the slate frame
  // the calculator
  await page.getByTestId("ws-calc").fill("2897.8/305");
  await expect(page.getByTestId("ws-calc-out")).toHaveText("9.50098");

  // a miss: told which way, not the engine's number
  await page.getByTestId("ws-answer-mwir-share").fill("10");
  await page.getByTestId("ws-answer-lwir-share").fill("27");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("Not yet");
  await expect(page.getByTestId("ws-debrief")).toContainText("too high");
  await expect(page.getByTestId("ws-ref-lwir-share")).toHaveCount(0);
  await expect(page.getByTestId("ws-lock")).toHaveCount(0);

  await page.getByTestId("ws-revise").click();
  await page.getByTestId("ws-hint").click();
  await page.getByTestId("ws-answer-mwir-share").fill("1.5");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds");
  await expect(page.getByTestId("ws-ref-mwir-share")).toHaveText("1.43 %");
  await expect(page.getByTestId("ws-ref-lwir-share")).toHaveText("26.7 %");
  await expect(page.getByTestId("ws-stars")).toContainText("★★★");            // right prediction; the hint is free in Chapter 1 (W48)
  await expect(page.locator(".ws-physics .katex").first()).toBeVisible();

  await axe(page);                                                            // waits out the debrief's fade-in first

  await expect(page.getByTestId("ws-ledger")).toHaveCount(0);                // no ledger on screen (Zach, 2026-12-13)
  await expect(page.getByTestId("ws-rationale")).toHaveCount(0);             // and no reason asked to lock
  await page.getByTestId("ws-lock").click();
  await expect(page.getByTestId("ws-position")).toContainText("Brightest Is Not Best");
  const kept = await page.evaluate(() => JSON.parse(localStorage.getItem("wyrmsight.save.v1") ?? "{}").ledger[0].rationale);
  expect(kept).toContain("warm bodies glow at long wavelengths");             // the prediction's reason is kept in the save

  await page.reload();                                                        // autosave: resumes at the next puzzle
  await expect(page.getByTestId("ws-position")).toContainText("Brightest Is Not Best");
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-restart").click();
  await page.getByTestId("ws-confirm-yes").click();
  await expect(page.getByTestId("ws-brief")).toContainText("305 K");
});

test("puzzle 1.1: story, slice table, labelled hint ladder, and the working after a miss", async ({ page }) => {
  await fresh(page);
  await expect(page.getByTestId("ws-story")).toContainText("Alchemist");                     // starts in the story
  await page.getByTestId("ws-to-predict").click();
  await page.getByLabel("Middle Glow 3–5 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  // what to work from: the 305 K slice table and both reference cards; the spectrum waits under "Other reference"
  await expect(page.getByTestId("ws-slice-table")).toContainText("Share of a 305 K body's glow");
  await expect(page.getByTestId("ws-slice-table")).toContainText("3–4 µm");
  await expect(page.getByTestId("ws-spectrum-slate")).toBeHidden();
  await page.getByTestId("ws-other-reference").locator("summary").click();
  await expect(page.getByTestId("ws-spectrum-slate")).toBeVisible();
  await expect(page.getByTestId("ws-card-wien-peak")).toBeVisible();
  await expect(page.getByTestId("ws-card-band-share-sum")).toBeVisible();
  // the ladder: nudge, equation, worked example, first step
  for (let i = 0; i < 4; i++) await page.getByTestId("ws-hint").click();
  await expect(page.getByTestId("ws-hint-nudge")).toContainText("where the drake's curve peaks");
  await expect(page.getByTestId("ws-hint-equation")).toContainText("2897.8 µm·K");
  await expect(page.getByTestId("ws-hint-worked_example")).toContainText("1500 K forge");
  await expect(page.getByTestId("ws-hint-first_step")).toContainText("3–4 µm slice");
  await expect(page.getByTestId("ws-hint")).toHaveCount(0);
  await axe(page);

  // a miss, then the working with this problem's numbers
  await page.getByTestId("ws-answer-mwir-share").fill("20");
  await page.getByTestId("ws-answer-lwir-share").fill("5");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("Not yet");
  await expect(page.getByTestId("ws-ref-mwir-share")).toHaveCount(0);
  await page.getByTestId("ws-show-working").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("here is the working");
  await expect(page.getByTestId("ws-ref-mwir-share")).toHaveText("1.43 %");
  await expect(page.getByTestId("ws-working-mwir-share")).toContainText("Adding the one-micron slices");
  await expect(page.getByTestId("ws-show-working")).toHaveCount(0);
  await axe(page);
  await page.getByTestId("ws-revise").click();
  await page.getByTestId("ws-answer-mwir-share").fill("1.43");
  await page.getByTestId("ws-answer-lwir-share").fill("26.7");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds");
  await expect(page.getByTestId("ws-stars")).toContainText("★★☆");          // wrong prediction; hints are free in Chapter 1 (W48)
});

test("Prologue: lesson, peaks with a wrong answer that teaches, slices, then Chapter 1", async ({ page }) => {
  await newcomer(page);
  await expect(page.getByTestId("ws-position")).toContainText("Prologue: The Aerie Calls");
  // 0.1: the story comes first, then the explorable spectrum
  await expect(page.getByTestId("ws-story")).toContainText("Dusk at the Aerie");
  await expect(page.getByTestId("ws-spectrum-table-lesson-2")).toContainText("305 K copper drake");
  await page.getByTestId("ws-spec-extra-on").check();
  await expect(page.getByTestId("ws-spectrum-table-lesson-2")).toContainText("620 K your body");
  await page.getByTestId("ws-spec-band-on").check();
  await expect(page.getByTestId("ws-spectrum-table-lesson-2")).toContainText("Share in 8–12 µm");
  await expect(page.getByTestId("ws-spectrum-table-lesson-2")).toContainText("work it out");   // story bodies stay hidden
  await page.getByTestId("ws-derivation").locator("summary").click();
  for (let i = 0; i < 4; i++) await page.getByTestId("ws-derive-next").click();
  await expect(page.getByTestId("ws-card-wien-peak")).toContainText("2897.8 µm·K");
  await axe(page);

  // 0.2: a wrong forge peak shows how to get there
  await page.getByTestId("ws-next").click();
  await expect(page.getByTestId("ws-brief")).toContainText("peak equation");
  await expect(page.getByTestId("ws-card-wien-peak")).toBeVisible();
  await page.getByTestId("ws-answer-peak-drake").fill("9.5");
  await page.getByTestId("ws-answer-peak-forge").fill("3");
  await page.getByTestId("ws-answer-peak-stone").fill("11.6");
  await page.getByTestId("ws-check").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("Here is the working");
  await expect(page.getByTestId("ws-ref-peak-forge")).toHaveText("1.93 µm");
  await expect(page.getByTestId("ws-debrief")).toContainText("too high");
  await expect(page.getByTestId("ws-debrief").getByText("How to get there")).toBeVisible();
  await page.getByTestId("ws-answer-peak-forge").fill("1.93");
  await page.getByTestId("ws-check").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("Well worked");
  await axe(page);

  // 0.3: add the slices, compare with the plotted answer
  await page.getByTestId("ws-next").click();
  await expect(page.getByTestId("ws-slice-table")).toContainText("8–9 µm");
  await page.getByTestId("ws-hint").click();
  await expect(page.locator(".ws-hint")).toContainText("four slices");
  await page.getByTestId("ws-answer-stone-8-12").fill("20.6");
  await page.getByTestId("ws-check").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("Well worked");
  await expect(page.getByTestId("ws-ref-stone-8-12")).toHaveText("20.65 %");
  await expect(page.getByTestId("ws-spectrum-table-compare")).toContainText("20.65 %");

  // progress survives a reload; finishing opens puzzle 1.1, and the ledger is untouched
  await page.reload();
  await expect(page.getByTestId("ws-slice-table")).toBeVisible();
  // the Artificer's handoff: why the guild trusts the player, and the first task, before Chapter 1 begins
  await expect(page.getByTestId("ws-next")).toHaveText("Next: The First Real Glass");
  await expect(page.getByRole("button", { name: "Skip the Prologue" })).toBeVisible();
  await page.getByTestId("ws-next").click();
  await expect(page.getByTestId("ws-handoff")).toBeVisible();
  await expect(page.locator("#ws-title")).toBeFocused();
  await expect(page.getByTestId("ws-intro-kicker")).toHaveText("Prologue · Before Chapter 1");
  await expect(page.getByTestId("ws-mentor")).toHaveAttribute("data-mentor", "artificer");
  await expect(page.getByTestId("ws-handoff-story")).toContainText("your first task is the Alchemist's");
  await expect(page.getByRole("button", { name: "Skip the Prologue" })).toHaveCount(0);
  await axe(page);
  await page.getByTestId("ws-back").click();
  await expect(page.getByTestId("ws-slice-table")).toBeVisible();
  await page.getByTestId("ws-next").click();
  await page.getByTestId("ws-begin").click();
  await expect(page.getByTestId("ws-brief")).toContainText("305 K");
  await expect(page.getByTestId("ws-position")).toContainText("Can Heat Be Seen?");
  await page.reload();
  await expect(page.getByTestId("ws-brief")).toContainText("305 K");
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-open-prologue").click();
  await expect(page.getByTestId("ws-prologue")).toBeVisible();
});

for (const scheme of ["light", "dark"] as const) {
  test(`axe: Prologue lesson and step, ${scheme} theme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await newcomer(page);
    await expect(page.getByTestId("ws-spectrum-table-lesson-2")).toBeVisible();
    await axe(page);
    await page.getByTestId("ws-next").click();
    await page.getByTestId("ws-hint").click();
    await expect(page.getByTestId("ws-card-wien-peak")).toBeVisible();
    await axe(page);
  });

  test(`axe: Wyrmsight brief and slate, ${scheme} theme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await fresh(page);
    await page.getByTestId("ws-to-predict").click();
    await page.getByLabel("Middle Glow 3–5 µm").check();
    await giveReason(page);
    await page.getByTestId("ws-commit").click();
    await page.getByTestId("ws-hint").click();
    await axe(page);
  });
}

/** A player who has locked 1.1 (seeded through the API, as the 1.1 test plays it by hand). */
async function afterOneOne(page: Page) {
  await fresh(page);
  await page.evaluate(async () => {
    const c = await (await fetch("api/wyrmsight/campaign")).json();
    const r = await fetch("api/wyrmsight/lock", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ save: c.new_save, puzzle: "ch1-p1-heat-seen", answers: { "mwir-share": 0.0143, "lwir-share": 0.267 },
        prediction: "Far Glow 8–12 µm", hints_used: 0, rationale: "A warm drake glows mostly in the Far Glow." }),
    });
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify((await r.json()).save));
  });
  await page.reload();
  await expect(page.getByTestId("ws-position")).toContainText("Brightest Is Not Best");
}

/** A chapter lesson stands before its puzzle until it is read. */
async function readLesson(page: Page, title: string) {
  await expect(page.getByTestId("ws-chapter-lesson")).toContainText(title);
  await page.getByTestId("ws-lesson-continue").click();
  await expect(page.getByTestId("ws-brief")).toBeVisible();
}

async function predictAndDesign(page: Page, prediction: string) {
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId(`ws-predict-${prediction}`).check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-design")).toBeVisible();
}

async function lockWith(page: Page) {
  await page.getByTestId("ws-lock").click();
}

test("Chapter 1: band choice, roosting hours, First Proving, redeploy report, chapter end", async ({ page }) => {
  test.setTimeout(120_000);
  await afterOneOne(page);

  // the chapter's lesson comes before 1.2, once (PLAN.md W53)
  await readLesson(page, "Reach, and the Whole Crystal");

  // 1.2: the brighter-looking choice falls short; the other holds
  await predictAndDesign(page, "MWIR");
  await expect(page.getByTestId("ws-fire")).toBeDisabled();                    // no glow-colour chosen yet
  await page.getByTestId("ws-u-band-LWIR").check();
  await expect(page.getByTestId("ws-reach-noon")).toContainText("km", { timeout: 20_000 });
  await expect(page.getByTestId("ws-reach-plot")).toBeVisible();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("Not yet");
  await expect(page.getByTestId("ws-req-noon")).toHaveText("falls short");
  await page.getByTestId("ws-revise").click();
  await page.getByTestId("ws-u-band-MWIR").check();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds");
  await expect(page.getByTestId("ws-prediction-result")).toContainText("(right)");
  await axe(page);
  await lockWith(page);

  // 1.3: scrub the hour, read where the curves cross, mark a window
  await expect(page.getByTestId("ws-position")).toContainText("The Roosting Drake");
  await readLesson(page, "When Rock and Drake Glow Alike");
  await page.getByTestId("ws-to-predict").click();                              // 1.3 has no table to promise
  await expect(page.getByTestId("ws-predict-note")).toHaveText(/what you have learned so far\. The controls and their plots open once you commit\./);
  await page.getByTestId("ws-predict-dawn").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-diurnal-plot")).toBeVisible({ timeout: 20_000 });
  await page.getByTestId("ws-u-site.local_hour").fill("6");
  await expect(page.getByTestId("ws-u-site.local_hour-value")).toHaveText("06:00");
  await expect(page.getByTestId("ws-design")).toContainText("Hour of the day");          // not "the crossing hour"
  await page.getByTestId("ws-answer-hardest-hours-lo").fill("5.5");
  await page.getByTestId("ws-answer-hardest-hours-hi").fill("7");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds");
  await expect(page.getByTestId("ws-ref-hardest-hours")).toHaveText("06:06 and 17:17");
  await lockWith(page);

  // the First Proving: noon and dusk, with the reach split by stage between them
  await expect(page.getByTestId("ws-position")).toContainText("The First Proving");
  await expect(page.getByTestId("ws-needed")).toContainText("at least 12.4 km at every step (noon, dusk)");
  await predictAndDesign(page, "LWIR");
  await page.getByTestId("ws-u-band-LWIR").check();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds");
  await expect(page.getByTestId("ws-proving-seal")).toContainText("The First Proving");   // art U2: the guild's seal
  await expect(page.getByTestId("ws-attr-dusk")).toContainText("heat-mark", { timeout: 20_000 });
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-lens-real").click();                              // the Lens: same numbers, real terms
  await expect(page.getByTestId("ws-attr-dusk")).toContainText("Surface radiance");
  await expect(page.getByTestId("ws-u-band-LWIR").locator("..")).toContainText("LWIR");
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-lens-guild").click();
  await expect(page.getByTestId("ws-u-band-LWIR").locator("..")).toContainText("Far Glow");
  await lockWith(page);

  // the redeploy request fires on the First Proving's lock; the Far Glow still holds
  await expect(page.getByTestId("ws-request")).toContainText("The Aerie redeploys to the Steaming South", { timeout: 30_000 });
  await expect(page.getByTestId("ws-request-pass")).toContainText("holds the reach");
  // the request stands under the painting of where the Aerie goes (art B2), named on its chip
  await expect(page.getByTestId("ws-backdrop")).toHaveAttribute("data-scene", "steaming-south");
  await expect(page.getByTestId("ws-backdrop-place")).toHaveText("The Steaming South");
  await expect(page.getByTestId("ws-request")).toContainText("sky-drink");
  await axe(page);
  await page.getByTestId("ws-request-continue").click();

  await expect(page.getByTestId("ws-chapter-end")).toContainText("Chapter 1 complete");
  await expect(page.getByTestId("ws-end-map")).toHaveCount(0);                   // Chapter 1 has its painted end scene
  await expect(page.getByTestId("ws-chapter-end")).toContainText("Choose the Glow · Far Glow");
  // the closing scene: the Prologue's riders come back, the Master Artificer tells it, and each mentor says what it did
  await expect(page.getByTestId("ws-outro")).toContainText("What the Glass Saw");
  await expect(page.getByTestId("ws-outro").getByTestId("ws-mentor")).toHaveAttribute("data-mentor", "artificer");
  await expect(page.getByTestId("ws-outro-story")).toContainText("The same two riders");
  for (const m of ["alchemist", "weather-scholar", "old-rider", "artificer"]) {
    await expect(page.getByTestId(`ws-outro-voice-${m}`)).toBeVisible();
  }
  await expect(page.getByTestId("ws-outro-voice-old-rider").getByTestId("ws-portrait-old-rider")).toBeVisible();
  await expect(page.getByRole("article", { name: "What the Glass Saw" })).toBeVisible();
  await expect(page.getByTestId("ws-drake-wings-raised")).toBeVisible();        // art: the drake raises its wings
  await expect(page.getByTestId("ws-medal-end")).toBeVisible();
  await axe(page);
  await page.getByTestId("ws-chapter-continue").click();
  await expect(page.getByTestId("ws-position")).toContainText("Chapter 2");
  await page.reload();
  await expect(page.getByTestId("ws-position")).toContainText("The Thirsty Sky");
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-map-ch1")).toContainText("locked in");
  await expect(page.getByTestId("ws-map-ch1").getByRole("img", { name: "Proving passed" })).toBeVisible();
});

test("saving: a reload resumes mid-puzzle, a save file loads, and an engine change regrades", async ({ page }) => {
  await fresh(page);
  await page.getByTestId("ws-to-predict").click();
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-answer-mwir-share").fill("1.5");
  await page.getByTestId("ws-hint").click();
  // the autosave lands after the render: wait for it, so the reload does not race it
  await expect.poll(() => page.evaluate(() => localStorage.getItem("wyrmsight.save.v1") ?? "")).toContain('"hintsShown":1');
  await page.reload();                                                        // resumes with the slate as it was
  await expect(page.getByTestId("ws-answer-mwir-share")).toHaveValue("1.5");
  await expect(page.getByTestId("ws-predict")).toContainText("Far Glow 8–12 µm");
  await expect(page.getByTestId("ws-hint-nudge")).toBeVisible();
  await page.getByTestId("ws-answer-lwir-share").fill("27");
  await page.getByTestId("ws-fire").click();
  await page.getByTestId("ws-lock").click();
  await expect(page.getByTestId("ws-position")).toContainText("Brightest Is Not Best");

  // the save file: download, start over, load it back
  await page.getByTestId("ws-menu").click();
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("ws-download").click()]);
  const text = await (await dl.createReadStream())!.toArray().then((c) => Buffer.concat(c).toString());
  const saved = JSON.parse(text);
  expect(saved.ledger[0].answers).toEqual({ "mwir-share": 0.015, "lwir-share": 0.27 });
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-restart").click();
  await page.getByTestId("ws-confirm-yes").click();
  await expect(page.getByTestId("ws-position")).toContainText("Can Heat Be Seen?");
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-upload").setInputFiles({ name: "game.wyrmsight.json", mimeType: "application/json", buffer: Buffer.from(text) });
  await expect(page.getByTestId("ws-save-note")).toContainText("Loaded game.wyrmsight.json");
  await expect(page.getByTestId("ws-position")).toContainText("Brightest Is Not Best");
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-upload").setInputFiles({ name: "junk.json", mimeType: "application/json", buffer: Buffer.from("{nope") });
  await expect(page.getByTestId("ws-save-note")).toContainText("not a save file");

  // an older engine in the save: every decision is judged again on load
  saved.engine.model_version = "0.0.1";
  await page.evaluate((s) => localStorage.setItem("wyrmsight.save.v1", JSON.stringify(s)), saved);
  await page.reload();
  await expect(page.getByTestId("ws-regrade")).toContainText("1 regraded, 0 changed");
  await expect(page.getByTestId("ws-regrade-same")).toBeVisible();
  await axe(page);
  await page.getByTestId("ws-regrade-continue").click();
  await expect(page.getByTestId("ws-position")).toContainText("Brightest Is Not Best");
  await page.reload();                                                        // the regraded save carries this engine
  await expect(page.getByTestId("ws-regrade")).toHaveCount(0);
});

test("UX 1: on 1440x900 puzzle 1.1 shows the needed rows, the card in use and every answer box without scrolling", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await fresh(page);
  await page.getByTestId("ws-to-predict").click();
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-answer-lwir-share")).toBeVisible();
  await page.waitForTimeout(400);                                              // let the one-time scroll settle
  const inView = async (loc: import("@playwright/test").Locator) => {
    const b = await loc.boundingBox();
    expect(b, "element has a box").not.toBeNull();
    expect(b!.y).toBeGreaterThanOrEqual(0);
    expect(b!.y + b!.height).toBeLessThanOrEqual(900);
  };
  for (const lo of ["3", "4", "8", "11"]) await inView(page.getByTestId(`ws-slice-${lo}`));
  await inView(page.locator(".ws-work-material .ws-eqcard").first());
  await inView(page.getByTestId("ws-answer-mwir-share"));
  await inView(page.getByTestId("ws-answer-lwir-share"));
  // rows far from the bands are trimmed until asked for, and other reference is collapsed
  await expect(page.getByTestId("ws-slice-19")).toHaveCount(0);
  await expect(page.getByTestId("ws-other-reference")).not.toHaveAttribute("open", "");
  await page.getByTestId("ws-slices-all").click();
  await expect(page.getByTestId("ws-slice-19")).toBeVisible();
  // 1.1 asks for no peak, so no "read it off the plot" peak table anywhere
  await page.getByTestId("ws-other-reference").locator("summary").click();
  await expect(page.getByTestId("ws-spectrum-slate")).toBeVisible();
  await expect(page.getByText("read it off the plot")).toHaveCount(0);
});

test("UX 1: on a phone the answer boxes come straight after the table", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await fresh(page);
  await page.getByTestId("ws-to-predict").click();
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  const table = await page.getByTestId("ws-slice-table").boundingBox();
  const answer = await page.getByTestId("ws-answer-mwir-share").boundingBox();
  expect(answer!.y).toBeGreaterThan(table!.y + table!.height);
  expect(answer!.y - (table!.y + table!.height)).toBeLessThan(250);
});

test("UX 2: the table is not in the page until the prediction is committed, with a reason", async ({ page }) => {
  await fresh(page);
  const hidden = async () => {
    for (const id of ["ws-work", "ws-slice-table", "ws-spectrum-slate", "ws-other-reference", "ws-card-band-share-sum"])
      await expect(page.getByTestId(id)).toHaveCount(0);
    expect(await page.content()).not.toContain("each one-micron slice");     // not even hidden or collapsed
  };
  await hidden();                                                              // the brief
  await page.getByTestId("ws-to-predict").click();
  await hidden();                                                              // the prediction
  await page.getByLabel("Far Glow 8–12 µm").check();
  await expect(page.getByTestId("ws-commit")).toBeDisabled();
  await expect(page.getByTestId("ws-commit-why")).toContainText("Pick a reason or write one");
  await page.getByTestId("ws-reason-warm-glows-long").check();
  await page.getByTestId("ws-reason-own").fill("the drake is barely warm");
  await hidden();
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-slice-table")).toBeVisible();
  await expect(page.getByTestId("ws-predict")).toContainText("because “The drake is only warm, and warm bodies glow at long wavelengths” and “the drake is barely warm”");

  // a miss: the prediction sits beside the result, and the reason's note waits for the estimate
  await page.getByTestId("ws-answer-mwir-share").fill("20");
  await page.getByTestId("ws-answer-lwir-share").fill("5");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-prediction-result")).toContainText("You predicted");
  await expect(page.getByTestId("ws-prediction-result")).toContainText("the drake is barely warm");
  await expect(page.getByTestId("ws-reason-note")).toContainText("Once it holds");
  await expect(page.getByTestId("ws-prediction-result")).toContainText("Hidden until your estimate holds");
  await expect(page.getByTestId("ws-prediction-result")).not.toContainText("(right)");    // a right guess is not confirmed early
  await page.getByTestId("ws-revise").click();
  await page.getByTestId("ws-answer-mwir-share").fill("1.4");
  await page.getByTestId("ws-answer-lwir-share").fill("26");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-prediction-result")).toContainText("(right)");
  await expect(page.getByTestId("ws-reason-note")).toContainText("The working agrees");
  await axe(page);
});

test("UX 3: the spectrum reads plainly: relative glow, no 1e ticks, a readout by keys and touch, peaks after the step", async ({ page }) => {
  await page.goto("/?view=wyrmsight");
  await page.evaluate(() => {
    localStorage.clear();
    localStorage.setItem("wyrmsight.prologue.v1", JSON.stringify({ step: 1, done: false }));    // 0.2, the peak step
  });
  await page.reload();
  const fig = page.getByTestId("ws-spectrum-method");
  await expect(fig.locator(".ws-legend li")).toHaveText(["305 K copper drake", "1500 K forge", "250 K cold stone"]);
  await expect(page.getByTestId("ws-true-scale-method")).not.toBeChecked();              // relative glow by default
  await expect(fig).toHaveAttribute("data-peaks", "0");                                    // no peak dots before the step
  await page.waitForFunction(() => !!(document.querySelector('[data-testid="ws-spectrum-method"] .chart') as unknown as { __uplot?: unknown })?.__uplot);
  const info = await page.evaluate(() => {
    type U = { axes: { _values?: string[]; label?: string }[]; data: number[][]; valToPos: (v: number, s: string) => number;
      scales: { x: { min: number; max: number } } };
    const u = (document.querySelector('[data-testid="ws-spectrum-method"] .chart') as unknown as { __uplot: U }).__uplot;
    const peaks = u.data.slice(1).map((ys) => { let k = 0; ys.forEach((y, i) => { if (y > ys[k]) k = i; }); return { x: u.data[0][k], y: ys[k] }; });
    return { ticks: u.axes.flatMap((a) => a._values ?? []), labels: u.axes.map((a) => a.label), peaks,
      px: peaks.map((p) => u.valToPos(p.x, "x")), x: [u.scales.x.min, u.scales.x.max] };
  });
  expect(info.ticks.length).toBeGreaterThan(4);
  expect(info.ticks.filter((t) => /\de|e[+-]?\d/i.test(t))).toEqual([]);                  // plain numbers only
  expect(info.labels).toEqual(["Wavelength (µm)", "Relative glow (peak = 1)"]);
  expect(info.x).toEqual([0, 25]);
  for (const p of info.peaks) { expect(p.y).toBeCloseTo(1, 2); expect(p.x).toBeLessThan(25); }   // all three visible
  const px = [...info.px].sort((a, b) => a - b);
  for (let i = 1; i < px.length; i++) expect(px[i] - px[i - 1]).toBeGreaterThan(20);           // peaks distinguishable

  // the readout: hint first, then the keyboard, then touch
  const readout = page.getByTestId("ws-readout-method");
  await expect(readout).toContainText("Move over the plot to read a wavelength and its glow");
  await page.getByTestId("ws-plot-method").focus();
  await page.keyboard.press("ArrowRight");
  await expect(readout).toContainText("At 10.1 µm");
  await page.keyboard.press("Shift+ArrowLeft");
  await expect(readout).toContainText("At 9.1 µm");
  await expect(readout).toContainText("copper drake");
  const box = (await page.locator('[data-testid="ws-spectrum-method"] .u-over').boundingBox())!;
  await page.getByTestId("ws-plot-method").dispatchEvent("pointerdown", { pointerType: "touch", clientX: box.x + box.width * 0.2, clientY: box.y + 20, bubbles: true });
  await expect(readout).toContainText("At 5.0 µm");

  // true brightness is a choice, with its own words
  await page.getByTestId("ws-true-scale-method").check();
  await expect(fig).toContainText("ten times more");
  await expect(readout).toContainText("W m⁻² sr⁻¹ µm⁻¹");

  // after checking the peak step, the peaks are marked
  for (const inp of await page.locator('[data-testid^="ws-answer-"]').all()) await inp.fill("9.5");
  await page.getByTestId("ws-check").click();
  await expect(fig).toHaveAttribute("data-peaks", "3");
});

test("UX 4: learning is never penalised: free working, feedback that names the slip, Try again beside the boxes", async ({ page }) => {
  const COST = /(working|hint)[^.]*\b(cost|costs|lose|loses|star)\b/i;
  await newcomer(page);
  expect(await page.locator("main").innerText()).not.toMatch(COST);                // the Prologue
  await fresh(page);
  await expect(page.getByTestId("ws-stars-note")).toContainText("hints and the working are free");   // the rule, once, first
  await page.getByTestId("ws-to-predict").click();
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-stars-note")).toHaveCount(0);
  // a common slip: only the 3–4 µm row for the Middle Glow
  await page.getByTestId("ws-answer-mwir-share").fill("0.24");
  await page.getByTestId("ws-answer-lwir-share").fill("26.7");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-slip-mwir-share")).toContainText("equals the 3–4 µm row only");
  await expect(page.getByTestId("ws-debrief")).toBeInViewport();
  expect(await page.locator("main").innerText()).not.toMatch(COST);
  await expect(page.getByText("Seeing the working is free in this chapter.")).toBeVisible();
  // the working, then Try again: it stays open beside the boxes
  await page.getByTestId("ws-show-working").click();
  await expect(page.getByTestId("ws-working-mwir-share")).toBeVisible();
  await page.getByTestId("ws-revise").click();
  const last = page.locator(".ws-slate").getByTestId("ws-last-try");
  await expect(last).toContainText("3–4 µm row only");
  await expect(last.locator("details.ws-physics")).toHaveAttribute("open", "");
  await expect(last).toBeInViewport();
  await expect(page.getByTestId("ws-answer-mwir-share")).toBeInViewport();
  await page.getByTestId("ws-answer-mwir-share").fill("1.43");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-stars")).toContainText("★★★");                // the working cost nothing
  await expect(page.getByTestId("ws-stars")).toContainText("free in this chapter");
  await expect(page.getByTestId("ws-last-try")).toHaveCount(0);
});

/** Every control in the Wyrmsight view that is smaller than 44 x 44 px (a checkbox or radio counts its label). */
async function smallControls(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    for (const el of document.querySelectorAll<HTMLElement>('.ws button, .ws a[href], .ws input:not([type=hidden]), .ws select, .ws textarea, .ws summary, .ws [tabindex="0"]')) {
      const inp = el as HTMLInputElement;
      const t = inp.type === "checkbox" || inp.type === "radio" ? (el.closest("label") ?? el) : el;
      const r = t.getBoundingClientRect();
      if ((!r.width && !r.height) || !el.checkVisibility()) continue;              // not shown (e.g. a closed details)
      if (r.width < 43.5 || r.height < 43.5) out.push(`${el.tagName.toLowerCase()}[${el.dataset.testid ?? inp.type ?? ""}] ${Math.round(r.width)}x${Math.round(r.height)}`);
    }
    return out;
  });
}

for (const width of [360, 390, 768]) {
  test(`UX 5: no sideways scroll and no control under 44 px at ${width} px (Prologue and 1.1)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    const fits = async (where: string) => {
      const [sw, iw] = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
      expect(sw, `${where}: scrollWidth ${sw} > innerWidth ${iw}`).toBeLessThanOrEqual(iw);
      expect(await smallControls(page), where).toEqual([]);
    };
    for (const step of [0, 1, 2]) {
      await page.goto("/?view=wyrmsight");
      await page.evaluate((s) => { localStorage.clear(); localStorage.setItem("wyrmsight.prologue.v1", JSON.stringify({ step: s, done: false })); }, step);
      await page.reload();
      await expect(page.getByTestId("ws-prologue")).toBeVisible();
      await page.waitForTimeout(300);
      await fits(`prologue step ${step + 1}`);
    }
    await fresh(page);
    await fits("1.1 brief");
    await page.getByTestId("ws-menu").click();                                    // the header is the title and one menu
    await expect(page.getByTestId("ws-menu-panel")).toContainText("Expert tools");
    await fits("menu open");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("ws-menu-panel")).toHaveCount(0);
    await page.getByTestId("ws-to-predict").click();
    await fits("1.1 prediction");
    await page.getByLabel("Far Glow 8–12 µm").check();
    await giveReason(page);
    await page.getByTestId("ws-commit").click();
    await expect(page.getByTestId("ws-slice-table")).toBeVisible();
    await fits("1.1 design");
    await page.getByTestId("ws-answer-mwir-share").fill("0.24");
    await page.getByTestId("ws-answer-lwir-share").fill("26.7");
    await page.getByTestId("ws-fire").click();
    await expect(page.getByTestId("ws-debrief")).toBeVisible();
    await fits("1.1 debrief");
  });
}

test("UX 5: the header holds only the title, the position and one menu; plot controls stack on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await newcomer(page);
  await expect(page.locator(".ws-top").getByRole("button")).toHaveCount(2);               // the place (opens the map) and the menu
  await expect(page.getByTestId("ws-menu")).toBeVisible();
  await expect(page.locator(".ws-top a")).toHaveCount(0);
  const body = (await page.getByTestId("ws-ctl-body").first().boundingBox())!;
  const band = (await page.getByTestId("ws-ctl-band").first().boundingBox())!;
  expect(band.y).toBeGreaterThanOrEqual(body.y + body.height - 1);                   // "Shade a band" sits below "Add a body"
});

test("UX 6: a first-time visitor reaches Wyrmsight in one click; the engine pages stay one step away", async ({ page }) => {
  await page.goto("/");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await expect(page.getByTestId("landing-learn")).toBeFocused();                     // the default
  await expect(page.getByTestId("landing-explore")).toContainText("Explore the simulator");
  await page.getByTestId("landing-learn").click();                                    // one click
  await expect(page.getByTestId("ws-prologue")).toBeVisible();
  expect(new URL(page.url()).search).toBe("?view=wyrmsight");
  // the engine pages: off the Wyrmsight header, under Expert tools in the menu, with a note
  await expect(page.locator(".ws-top a")).toHaveCount(0);
  await page.getByTestId("ws-menu").click();
  await expect(page.getByTestId("ws-menu-panel")).toContainText("The full simulator");
  await expect(page.getByTestId("ws-expert-imager")).toHaveAttribute("href", "?view=imager");
  await expect(page.getByTestId("ws-expert-irst")).toHaveAttribute("href", "?view=irst");
  // the old addresses keep working
  await page.goto("/?view=imager");
  await expect(page.getByTestId("page-imager")).toBeVisible();
  await page.goto("/?view=irst");
  await expect(page.getByTestId("page-irst")).toBeVisible();
  await page.goto("/#s=7");                                                            // an old imager share link
  await expect(page.getByTestId("page-imager")).toBeVisible();
  await expect(page.getByTestId("landing")).toHaveCount(0);
});

test("UX 7: a chapter map from the title, a ledger that explains itself, a Start over that asks first, buttons that say why", async ({ page }) => {
  await newcomer(page);
  await expect(page.getByTestId("ws-ledger")).toHaveCount(0);                          // no ledger on screen
  await page.evaluate(() => localStorage.setItem("wyrmsight.prologue.v1", JSON.stringify({ step: 1, done: false })));
  await page.reload();                                                                  // 0.2: three answers to check
  await expect(page.getByTestId("ws-check")).toBeDisabled();
  await expect(page.getByTestId("ws-check-why")).toContainText("Fill in all three answers to check.");
  await expect(page.getByTestId("ws-ledger")).toHaveCount(0);
  await fresh(page);
  await expect(page.getByTestId("ws-ledger")).toHaveCount(0);
  // the map, from the title bar
  await page.getByTestId("ws-position").click();
  const map = page.getByTestId("ws-map");
  await expect(map).toBeVisible();
  await expect(page.getByTestId("ws-map-ch1")).toContainText("you are here");
  await expect(page.getByTestId("ws-map-unlock-2")).toContainText("Unlocks when you lock The First Proving");
  await expect(page.getByTestId("ws-map-ch2")).toContainText("(locked)");
  // the painted world map: you are at the Aerie; picking a place (by its shape or its button) marks its chapters
  await expect(page.getByTestId("ws-world")).toBeVisible();
  await expect(page.getByTestId("ws-world-here-aerie")).toHaveCount(1);
  await expect(page.getByTestId("ws-world-here-frostmarch")).toHaveCount(0);
  await expect(page.getByTestId("ws-world-frostmarch")).toContainText("(locked)");
  await page.getByTestId("ws-world-hit-steaming-south").click();
  await expect(page.getByTestId("ws-world-about")).toContainText("The Steaming South");
  await expect(page.getByTestId("ws-world-steaming-south")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("ws-map-ch2")).toHaveClass(/ws-map-sel/);
  await page.getByTestId("ws-world-aerie").click();
  await expect(page.getByTestId("ws-map-ch1")).toHaveClass(/ws-map-sel/);
  await expect(page.getByTestId("ws-map-ch2")).not.toHaveClass(/ws-map-sel/);
  await axe(page);
  await page.getByTestId("ws-map-close").click();
  await expect(page.getByTestId("ws-brief")).toBeVisible();
  // disabled primary buttons say why
  await page.getByTestId("ws-to-predict").click();
  await expect(page.getByTestId("ws-commit-why")).toContainText("Pick a prediction");
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-fire")).toBeDisabled();
  await expect(page.getByTestId("ws-fire-why")).toHaveText("Fill in both answers to test-fire.");
  await page.getByTestId("ws-answer-mwir-share").fill("1.43");
  await page.getByTestId("ws-answer-lwir-share").fill("26.7");
  await expect(page.getByTestId("ws-fire-why")).toHaveCount(0);
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-lock")).toBeEnabled();                 // nothing more to write before locking
  await page.getByTestId("ws-lock").click();
  await expect(page.getByTestId("ws-position")).toContainText("Brightest Is Not Best");
  // Start over: asks first, names what is lost, offers a download, and Cancel keeps everything
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-restart").click();
  const ask = page.getByTestId("ws-confirm-restart");
  await expect(ask).toContainText("1 locked-in puzzle");
  await expect(ask).toContainText("Your Prologue progress stays");
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("ws-confirm-download").click()]);
  expect(dl.suggestedFilename()).toBe("game.wyrmsight.json");
  await page.getByTestId("ws-confirm-cancel").click();
  await expect(page.getByTestId("ws-position")).toContainText("Brightest Is Not Best");
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-restart").click();
  await page.getByTestId("ws-confirm-yes").click();
  await expect(page.getByTestId("ws-position")).toContainText("Can Heat Be Seen?");
});

/** The data-part order of a reference card's four parts, top to bottom. */
async function cardOrder(page: Page, id: string): Promise<string[]> {
  return page.getByTestId(id).evaluate((el) => [...el.querySelectorAll("[data-part]")].map((n) => n.getAttribute("data-part") ?? ""));
}

test("UX 8: equation cards read words, equation, the puzzle's numbers put in, then the symbols", async ({ page }) => {
  await newcomer(page);
  await page.evaluate(() => localStorage.setItem("wyrmsight.prologue.v1", JSON.stringify({ step: 1, done: false })));
  await page.reload();                                                                  // 0.2: the drake's 305 K goes in
  const prologueCard = page.getByTestId("ws-card-wien-peak").first();
  await expect(prologueCard).toBeVisible();
  expect(await cardOrder(page, "ws-card-wien-peak")).toEqual(["words", "equation", "substitution", "symbols"]);
  await expect(prologueCard.locator('[data-part="substitution"]')).toContainText("With this puzzle's numbers");
  await expect(prologueCard.locator('[data-part="substitution"] .katex')).toContainText("305");
  await expect(prologueCard.locator('[data-part="symbols"] .katex').first()).toBeVisible();   // symbols set as in the equation
  await fresh(page);                                                                    // 1.1: the 3–5 µm band, slice by slice
  await page.getByTestId("ws-to-predict").click();
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  const band = page.getByTestId("ws-card-band-share-sum");
  await expect(band).toBeVisible();
  expect(await cardOrder(page, "ws-card-band-share-sum")).toEqual(["words", "equation", "substitution", "symbols"]);
  await expect(band.locator('[data-part="substitution"] .katex-mathml')).toContainText("3–4");
  await expect(band.locator('[data-part="substitution"]')).not.toContainText("%");    // numbers go in, the answer does not
  await axe(page);
});

test("Prologue 0.1: the plot answers what the learner does, and a Try it list says what to do", async ({ page }) => {
  await newcomer(page);
  const table = page.getByTestId("ws-spectrum-table-lesson-2");
  const legend = page.getByTestId("ws-spectrum-lesson-2").locator(".ws-legend li");
  await expect(legend).toHaveCount(3);
  await expect(page.getByTestId("ws-try")).toContainText("Try it (0 of 3)");
  // dragging the slider adds a body at once: no separate tick needed first
  const slider = page.getByTestId("ws-spec-extra");
  await expect(slider).toBeEnabled();
  await slider.focus();
  for (let i = 0; i < 5; i++) await slider.press("ArrowRight");
  await expect(legend).toHaveCount(4);
  await expect(page.getByTestId("ws-spec-extra-on")).toBeChecked();
  await expect(table).toContainText("770 K your body");
  await expect(table.locator("tr", { hasText: "your body" })).toContainText("µm");   // your own body's peak is shown
  await expect(page.getByTestId("ws-try-body")).toHaveAttribute("data-done", "true");
  await page.getByTestId("ws-true-scale-lesson-2").check();
  await expect(page.getByTestId("ws-try-true")).toHaveAttribute("data-done", "true");
  // typing a band edge shades it
  await page.getByLabel("Band short edge, µm").fill("3");
  await expect(page.getByTestId("ws-spec-band-on")).toBeChecked();
  await expect(table).toContainText("Share in 3–12 µm");
  await expect(page.getByTestId("ws-try")).toContainText("Try it (3 of 3)");
  await expect(page.getByTestId("ws-try")).toContainText("That is the whole spectrum");
  await axe(page);
});

test("plain words: a player never reads \"engine\" (landing, Prologue, 1.1 and its debrief)", async ({ page }) => {
  const noEngine = async () => expect(await page.locator("body").innerText()).not.toMatch(/engine/i);
  await page.goto("/");
  await noEngine();
  await newcomer(page);
  await noEngine();
  await fresh(page);
  await page.getByTestId("ws-menu").click();
  await noEngine();
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-to-predict").click();
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-answer-mwir-share").fill("0.24");
  await page.getByTestId("ws-answer-lwir-share").fill("26.7");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toBeVisible();
  await page.locator("details").evaluateAll((ds) => ds.forEach((d) => ((d as HTMLDetailsElement).open = true)));
  await noEngine();
});

/** Chapter 1 locked at the guild's reference designs, through the API; the game opens on Chapter 2. */
async function afterChapterOne(page: Page) {
  await fresh(page);
  const ok = await page.evaluate(async () => {
    const c = await (await fetch("api/wyrmsight/campaign")).json();
    let save = c.new_save;
    const steps: [string, Record<string, unknown>][] = [
      ["ch1-p1-heat-seen", { answers: { "mwir-share": 0.0143, "lwir-share": 0.267 }, prediction: "Far Glow 8–12 µm" }],
      ["ch1-p2-brightest", { candidate: { band: "MWIR" }, prediction: "MWIR" }],
      ["ch1-p3-roosting", { candidate: { "site.local_hour": 6.0 }, answers: { "hardest-hours": [6.0, 6.2] }, prediction: "dawn" }],
      ["ch1-proving", { candidate: { band: "LWIR" }, prediction: "LWIR" }],
    ];
    for (const [pid, j] of steps) {
      const r = await fetch("api/wyrmsight/lock", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ save, puzzle: pid, hints_used: 0, ...j }) });
      if (!r.ok) return `${pid}: ${await r.text()}`;
      save = (await r.json()).save;
    }
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify(save));
    return "ok";
  });
  expect(ok).toBe("ok");
  await page.reload();
  await expect(page.getByTestId("ws-position")).toContainText("Chapter 2");
}

test("Chapter 2: lessons first, engine-decided predictions with reasons, the fog plot, the Second Proving", async ({ page }) => {
  test.setTimeout(180_000);
  await afterChapterOne(page);

  // the lesson stands before 2.1, once; it can be read again from the brief
  await readLesson(page, "The Thirsty Sky");
  await page.reload();
  await expect(page.getByTestId("ws-chapter-lesson")).toHaveCount(0);
  await page.getByTestId("ws-reread-lesson").click();
  await expect(page.getByTestId("ws-chapter-lesson")).toContainText("Water vapour");
  await page.getByTestId("ws-lesson-continue").click();

  // 2.1: which colour reaches further in the Steaming South, the sky the bench judges? The Middle Glow; this player
  // thinks the air costs both colours alike and guesses the Far Glow, and the debrief says why that is wrong
  await page.getByTestId("ws-to-predict").click();
  await expect(page.getByTestId("ws-predict-MWIR")).toBeVisible();
  await expect(page.locator("body")).toContainText("Which glow-colour will reach further in the warm, wet Steaming South?");
  await page.getByTestId("ws-predict-LWIR").check();
  await page.getByTestId("ws-reason-same-share-of-both").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-u-band-MWIR").check();
  await expect(page.getByTestId("ws-reach-Frostmarch")).toContainText("km", { timeout: 30_000 });
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-prediction-result")).toContainText("Middle Glow");
  await expect(page.getByTestId("ws-debrief")).toContainText("The air does not treat them alike");
  await expect(page.getByTestId("ws-stars")).toContainText("★★☆");
  await expect(page.getByTestId("ws-stars")).toContainText("✓ finished · ✗ prediction not right · ✓ no hints");   // says which star is missing
  await expect(page.getByTestId("ws-sightlines")).toHaveCount(0);               // the sight-lines picture is 2.3's alone
  await axe(page);
  await lockWith(page);

  // 2.2: read the two Pd curves, divide; the working shows both reaches
  await readLesson(page, "Fog and Haze");
  await page.getByTestId("ws-to-predict").click();                              // nothing to predict: straight to the work
  await expect(page.getByTestId("ws-pd-plot")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("ws-answer-surviving-share").fill("0.19");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-working-surviving-share")).toContainText("28.0 km");
  await axe(page);
  await lockWith(page);

  // 2.3: the reach grows with height (decided by the lowest and highest patrol)
  await readLesson(page, "Height and Path");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-up").check();
  await page.getByTestId("ws-reason-less-in-the-wet").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-u-geometry.sensor_altitude_m").fill("6000");
  await expect(page.getByTestId("ws-reach-humid haze")).toContainText("km", { timeout: 30_000 });
  await expect(page.getByTestId("ws-sightlines")).toHaveCount(0);               // the pictogram waits for the graded answer
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-prediction-result")).toContainText("(right)");
  await expect(page.getByTestId("ws-debrief")).toContainText("23.2 km at 3 km up to 35.4 km");
  // after grading: the sight-lines pictogram, with its alt text, follows the prediction
  const lines = page.getByTestId("ws-debrief").getByTestId("ws-sightlines");
  await expect(lines).toBeVisible();
  await expect(lines.getByRole("img", { name: "Two sight lines of the same length to a low drake" })).toBeVisible();
  await expect(lines).toContainText("Same length, different air.");
  await axe(page);
  await expect(page.getByTestId("ws-stars")).toContainText("★★★");
  await lockWith(page);

  // the Second Proving: your locked colour and height in both skies
  await expect(page.getByTestId("ws-position")).toContainText("The Second Proving");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-yes").check();
  await page.getByTestId("ws-reason-dry-is-easier").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 60_000 });
  await expect(page.getByTestId("ws-prediction-result")).toContainText("(right)");
  await lockWith(page);
  await expect(page.getByTestId("ws-chapter-end")).toContainText("Chapter 2 complete", { timeout: 30_000 });
  await expect(page.getByTestId("ws-outro")).toHaveCount(0);                     // only Chapter 1 has a closing scene so far
  await expect(page.getByTestId("ws-chapter-end")).toContainText("The Thirsty Sky · Middle Glow");
  await expect(page.getByTestId("ws-chapter-end")).toContainText("Climb Above It · 6000 m");      // with its unit
  // its end painting (art E2) stands over the card, in place of the map strip
  const painting = page.getByTestId("ws-end-painting");
  await expect(painting).toHaveAttribute("data-painting", "both-skies-end");
  await expect(painting.locator("img")).toHaveAttribute("data-loaded", "true");
  await expect(page.getByTestId("ws-backdrop")).toHaveCount(0);
  await expect(page.getByTestId("ws-end-map")).toHaveCount(0);
  await axe(page);
});

test("Chapter 2 on a phone: the brief, the controls and the fog plot fit the screen; the map rings Chapter 2's places", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await afterChapterOne(page);
  const fits = async () => {
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  };

  // the map: Chapter 2 travels to both skies, away from the Aerie
  await page.getByTestId("ws-position").click();
  for (const id of ["steaming-south", "frostmarch"]) await expect(page.getByTestId(`ws-world-here-${id}`)).toHaveCount(1);
  await expect(page.getByTestId("ws-world-here-aerie")).toHaveCount(0);
  await page.getByTestId("ws-map-close").click();

  // 2.1: the brief opens the chapter with its title card (art C2), the drake inside the phone's crop, and the band choice
  // and the reach table fit
  await readLesson(page, "The Thirsty Sky");
  const card = page.getByTestId("ws-title-card");
  await expect(card).toHaveAttribute("data-card", "title-thirsty-sky");
  await expect.poll(() => card.locator("img").evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
  // the drake spans about 53% (head) to 82% (tail) across the painting
  const shown = await card.locator("img").evaluate((i: HTMLImageElement) => {
    const box = i.getBoundingClientRect();
    const scale = Math.max(box.width / i.naturalWidth, box.height / i.naturalHeight);
    const pos = parseFloat(getComputedStyle(i).objectPosition.split(" ")[0]) / 100;
    const left = (i.naturalWidth * scale - box.width) * pos / scale;
    return { left: left / i.naturalWidth, right: (left + box.width / scale) / i.naturalWidth };
  });
  expect(shown.left).toBeLessThan(0.5);
  expect(shown.right).toBeGreaterThan(0.85);
  await fits();
  await predictAndDesign(page, "MWIR");
  await page.getByTestId("ws-u-band-MWIR").check();
  await expect(page.getByTestId("ws-reach-Frostmarch")).toContainText("km", { timeout: 30_000 });
  await fits();
  expect((await page.getByTestId("ws-preview-table").boundingBox())!.width).toBeLessThanOrEqual(390);
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await fits();
  await lockWith(page);

  // 2.2: the Pd plot and the answer box fit, and the box is reachable straight after the plot
  await readLesson(page, "Fog and Haze");
  await page.getByTestId("ws-to-predict").click();
  const plot = page.getByTestId("ws-pd-plot");
  await expect(plot).toBeVisible({ timeout: 30_000 });
  await fits();
  expect((await plot.boundingBox())!.width).toBeLessThanOrEqual(390);
  await expect(page.getByTestId("ws-answer-surviving-share")).toBeVisible();
  await axe(page);
});

test("Chapter 2: a 2.1 save from when it asked yes/no predicts again instead of failing at Test-fire", async ({ page }) => {
  // Zach's bug: a draft saved while 2.1 asked "will the winner also hold the reach?" (yes/no) resumed with "no" committed
  // under the new glow-colour prompt, and Test-fire answered "prediction 'no' is not one of ['MWIR', 'LWIR']"
  test.setTimeout(120_000);
  await afterChapterOne(page);
  await readLesson(page, "The Thirsty Sky");
  await page.evaluate(() => {
    const save = JSON.parse(localStorage.getItem("wyrmsight.save.v1")!);
    save.position.draft = { puzzle: "ch2-p1-thirsty", phase: "design", prediction: "no",
      reason: { id: null, text: "If the glow is saturating in warmer, we need a band that has less percentage of the band" },
      answers: {}, candidate: { band: "MWIR" }, hintsShown: 0, workingShown: false };
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify(save));
  });
  await page.reload();
  await expect(page.getByTestId("ws-predict-MWIR")).toBeVisible({ timeout: 30_000 });   // back at predict, not the bench
  await expect(page.getByTestId("ws-fire")).toHaveCount(0);
  await expect(page.locator("body")).not.toContainText("is not one of");
  await page.getByTestId("ws-predict-MWIR").check();
  await page.getByTestId("ws-reason-wet-air-drinks-far-glow").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-u-band-MWIR").check();
  await expect(page.getByTestId("ws-reach-Frostmarch")).toContainText("km", { timeout: 30_000 });
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await expect(page.locator("body")).not.toContainText("is not one of");
});

test("Chapter 2: a 2.1 pick made when it asked about the Frostmarch predicts again under the Steaming South question", async ({ page }) => {
  // Zach: the prediction asked about the Frostmarch while the bench judged the Steaming South (PLAN.md W62). The choices
  // stayed MWIR and LWIR, so an old pick still "fits"; its reason id is gone, which marks the question as changed
  test.setTimeout(120_000);
  await afterChapterOne(page);
  await readLesson(page, "The Thirsty Sky");
  await page.evaluate(() => {
    const save = JSON.parse(localStorage.getItem("wyrmsight.save.v1")!);
    save.position.draft = { puzzle: "ch2-p1-thirsty", phase: "design", prediction: "LWIR",
      reason: { id: "wet-air-far-glow", text: "" }, answers: {}, candidate: { band: "MWIR" }, hintsShown: 0, workingShown: false };
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify(save));
  });
  await page.reload();
  await expect(page.getByTestId("ws-predict-MWIR")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("ws-fire")).toHaveCount(0);
  await expect(page.getByTestId("ws-predict-LWIR")).not.toBeChecked();
  await expect(page.locator("body")).toContainText("warm, wet Steaming South");
  await page.getByTestId("ws-predict-MWIR").check();
  await page.getByTestId("ws-reason-wet-air-drinks-far-glow").check();
  await page.getByTestId("ws-commit").click();
  // the draft now keeps the question it answered
  const kept = await page.evaluate(() => JSON.parse(localStorage.getItem("wyrmsight.save.v1")!).position.draft?.predictPrompt);
  expect(kept).toContain("Steaming South");
  await page.getByTestId("ws-u-band-MWIR").check();
  await expect(page.getByTestId("ws-reach-Steaming South")).toContainText("km", { timeout: 30_000 });
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-prediction-result")).toContainText("(right)");
});

test("art B1: the Aerie at dusk shows above the Prologue and Chapter 1 cards, and a phone keeps the brass tower", async ({ page }) => {
  await newcomer(page);
  const backdrop = page.getByTestId("ws-backdrop");
  await expect(backdrop).toHaveAttribute("data-scene", "aerie-dusk");
  await expect(backdrop).toHaveAttribute("aria-hidden", "true");
  await expect.poll(() => backdrop.locator("img").first().evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);

  await fresh(page);
  await expect(page.getByTestId("ws-title-card")).toBeVisible();     // 1.1's brief opens the chapter with its title card
  await expect(backdrop).toHaveCount(0);
  await page.getByTestId("ws-to-predict").click();
  await expect(backdrop).toBeVisible();
  await expect(page.getByTestId("ws-title-card")).toHaveCount(0);
  // not over the chapter map
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-map")).toBeVisible();
  await expect(backdrop).toHaveCount(0);
  await page.getByTestId("ws-position").click();

  // phone: the crop shifts right so the tower (77% across the 1680 px painting) is inside the strip
  await page.setViewportSize({ width: 390, height: 844 });
  const shown = await backdrop.locator("img").first().evaluate((i: HTMLImageElement) => {
    const box = i.getBoundingClientRect();
    const scale = Math.max(box.width / i.naturalWidth, box.height / i.naturalHeight);
    const pos = parseFloat(getComputedStyle(i).objectPosition.split(" ")[0]) / 100;
    const left = (i.naturalWidth * scale - box.width) * pos / scale;
    const k = 1680 / i.naturalWidth;            // srcset may pick the 840 px copy; measure in the 1680 px painting
    return { left: left * k, right: (left + box.width / scale) * k };
  });
  expect(shown.left).toBeLessThan(1170);      // tower's left edge in the painting
  expect(shown.right).toBeGreaterThan(1400);  // and its right edge
  const box = await backdrop.boundingBox();
  expect(box!.width).toBeLessThanOrEqual(390);
});

test("art D1 and L1: the drake perches on the ledge in Chapter 1, and 1.1 shows it through the heat-glass once the estimate holds", async ({ page }) => {
  await newcomer(page);
  await expect(page.getByTestId("ws-drake-perched")).toHaveCount(0);           // not in the Prologue
  await fresh(page);
  await expect(page.getByTestId("ws-drake-perched")).toHaveCount(0);           // the title card opens 1.1's brief
  await page.getByTestId("ws-to-predict").click();
  const drake = page.getByTestId("ws-drake-perched");
  await expect(drake).toBeVisible();
  await expect.poll(() => drake.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
  // inside the strip, on its lower half (once it has risen into place)
  await settle(page);
  const strip = (await page.getByTestId("ws-backdrop").boundingBox())!;
  const d = (await drake.boundingBox())!;
  expect(d.x).toBeGreaterThanOrEqual(strip.x);
  expect(d.x + d.width).toBeLessThanOrEqual(strip.x + strip.width);
  expect(d.y + d.height).toBeLessThanOrEqual(strip.y + strip.height);

  // a wrong estimate shows no heat-glass: it is lit only by the exact answers, which stay hidden until the estimate holds
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-answer-mwir-share").fill("30");
  await page.getByTestId("ws-answer-lwir-share").fill("20");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("Not yet");
  await expect(page.getByTestId("ws-heatglass")).toHaveCount(0);

  await page.getByTestId("ws-revise").click();
  await page.getByTestId("ws-answer-mwir-share").fill("1.43");
  await page.getByTestId("ws-answer-lwir-share").fill("26.7");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds");
  const panes = page.getByTestId("ws-heatglass-pane");
  await expect(panes).toHaveCount(2);
  await expect(panes.nth(0)).toContainText("Middle Glow 3–5 µm");
  await expect(panes.nth(1)).toContainText("Far Glow 8–12 µm");
  // one shared scale: the Far Glow drake is the hottest thing in view (white), the Middle Glow one about 5 % of it
  await expect(panes.nth(1)).toHaveAttribute("data-level", "1.0000");
  const mid = Number(await panes.nth(0).getAttribute("data-level"));
  expect(mid).toBeGreaterThan(0.04);
  expect(mid).toBeLessThan(0.07);
  // the view is plain white-hot greys: the brass frame never tints the drake
  const fill = await panes.nth(1).locator(".ws-glass-drake").evaluate((e) => getComputedStyle(e).backgroundColor);
  expect(fill).toBe("rgb(255, 244, 220)");
  await axe(page);
});

test("motion: one timing set; screens and steps fade in, a new screen opens at the top with its heading focused; the heat-glass ends on its exact reading; reduced motion is instant", async ({ page, browser }) => {
  // a Prologue step change: the new step fades in under the steady nav, and its title takes the focus
  await newcomer(page);
  await page.getByTestId("ws-next").click();
  const step = page.getByTestId("ws-step");
  expect(await step.evaluate((e) => [getComputedStyle(e).animationName, getComputedStyle(e).animationDuration])).toEqual(["ws-enter", "0.26s"]);
  await expect(page.locator("#ws-title")).toBeFocused();

  // 1.1 at the foot of the page: a lock opens the next screen at the top, faded in, heading focused
  await fresh(page);
  expect(await page.getByTestId("ws-screen").evaluate((e) => getComputedStyle(e).animationName)).toBe("ws-enter");
  await page.getByTestId("ws-to-predict").click();
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-answer-mwir-share").fill("1.43");
  await page.getByTestId("ws-answer-lwir-share").fill("26.7");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-heatglass")).toBeVisible();
  // the glass brightens by the drake layer's opacity only; its colour is the exact white-hot reading throughout
  const drake = page.getByTestId("ws-heatglass-pane").nth(1).locator(".ws-glass-drake");
  expect(await drake.evaluate((e) => getComputedStyle(e).backgroundColor)).toBe("rgb(255, 244, 220)");
  await settle(page);
  expect(await drake.evaluate((e) => getComputedStyle(e).opacity)).toBe("1");
  await page.getByTestId("ws-lock").scrollIntoViewIfNeeded();
  expect(await page.evaluate(() => scrollY)).toBeGreaterThan(0);
  await page.getByTestId("ws-lock").click();
  await expect(page.getByTestId("ws-chapter-lesson")).toBeVisible();
  await expect.poll(() => page.evaluate(() => scrollY)).toBe(0);
  await expect(page.locator("#ws-lesson-h")).toBeFocused();

  // the scene strip's painting is shown once loaded (not left at its fade-in start)
  await expect(page.locator(".ws-backdrop-art")).toHaveAttribute("data-loaded", "true");
  await settle(page);
  expect(await page.locator(".ws-backdrop-art").evaluate((e) => getComputedStyle(e).opacity)).toBe("1");

  // reduced motion: no duration anywhere, nothing left running
  const ctx = await browser.newContext({ reducedMotion: "reduce", viewport: { width: 390, height: 844 } });
  const rm = await ctx.newPage();
  await rm.goto("/?view=wyrmsight");
  await rm.evaluate(() => { localStorage.clear(); localStorage.setItem("wyrmsight.prologue.v1", JSON.stringify({ step: 2, done: true })); });
  await rm.reload();
  await expect(rm.getByTestId("ws-brief")).toBeVisible();
  expect(await rm.getByTestId("ws-screen").evaluate((e) => getComputedStyle(e).animationDuration)).toBe("0s");
  await rm.getByTestId("ws-menu").click();
  expect(await rm.getByTestId("ws-menu-panel").evaluate((e) => getComputedStyle(e).animationDuration)).toBe("0s");
  await rm.keyboard.press("Escape");
  await rm.getByTestId("ws-position").click();                                      // the world map's ring is still too
  await expect(rm.getByTestId("ws-world-here-aerie")).toHaveCount(1);
  expect(await rm.locator(".ws-world-here-pulse").evaluate((e) => getComputedStyle(e).animationDuration)).toBe("0s");
  expect(await rm.evaluate(() => document.getAnimations().filter((a) => a.playState === "running").length)).toBe(0);
  await ctx.close();
});

async function afterChapterTwo(page: Page) {
  await fresh(page);
  const ok = await page.evaluate(async () => {
    const c = await (await fetch("api/wyrmsight/campaign")).json();
    let save = c.new_save;
    const steps: [string, Record<string, unknown>][] = [
      ["ch1-p1-heat-seen", { answers: { "mwir-share": 0.0143, "lwir-share": 0.267 }, prediction: "Far Glow 8–12 µm" }],
      ["ch1-p2-brightest", { candidate: { band: "MWIR" }, prediction: "MWIR" }],
      ["ch1-p3-roosting", { candidate: { "site.local_hour": 6.0 }, answers: { "hardest-hours": [6.0, 6.2] }, prediction: "dawn" }],
      ["ch1-proving", { candidate: { band: "LWIR" }, prediction: "LWIR" }],
      ["ch2-p1-thirsty", { candidate: { band: "MWIR" }, prediction: "MWIR" }],
      ["ch2-p2-fog", { answers: { "surviving-share": 0.19 } }],
      ["ch2-p3-climb", { candidate: { "geometry.sensor_altitude_m": 6000.0 }, prediction: "up" }],
      ["ch2-proving", { prediction: "yes" }],
    ];
    for (const [pid, j] of steps) {
      const r = await fetch("api/wyrmsight/lock", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ save, puzzle: pid, hints_used: 0, ...j }) });
      if (!r.ok) return `${pid}: ${await r.text()}`;
      save = (await r.json()).save;
    }
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify(save));
    return "ok";
  });
  expect(ok).toBe("ok");
  await page.reload();
  await expect(page.getByTestId("ws-position")).toContainText("Chapter 3");
}

test("Chapter 3: the blur spot from a data sheet, a lens the drake can carry, a focal length that searches fast, the Third Proving", async ({ page }) => {
  test.setTimeout(240_000);
  await afterChapterTwo(page);

  // 3.1: the spot of the old F/12 glass, worked from its data sheet and the card
  await readLesson(page, "The Blur of Light");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-bigger").check();
  await page.getByTestId("ws-reason-slow-glass").check();
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-spec-sheet")).toContainText("15 µm");
  await page.getByTestId("ws-answer-spot").fill("123");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-prediction-result")).toContainText("(right)");
  await expect(page.getByTestId("ws-ref-spot")).toContainText("123");
  await expect(page.getByTestId("ws-coins")).toHaveCount(0);                     // a calculation flies nothing
  await axe(page);
  await lockWith(page);

  // Chapter 3's first lock brings the night raids (PLAN.md W67): the small hours and dusk join both locked Provings,
  // and the reference design holds in each; one letter, one heading per Proving, the Aerie at dusk behind it
  const request = page.getByTestId("ws-request");
  await expect(request).toContainText("Night raids begin", { timeout: 60_000 });
  await expect(page.getByTestId("ws-request-proving")).toHaveCount(2);
  await expect(page.getByTestId("ws-request-proving").nth(1)).toContainText("The Second Proving");
  await expect(page.getByTestId("ws-request-pass")).toHaveCount(2);
  await expect(request.locator(".ws-story-line")).toHaveCount(1);
  await expect(page.getByTestId("ws-backdrop")).toHaveAttribute("data-scene", "aerie-dusk");
  await axe(page);
  await page.getByTestId("ws-request-continue").click();

  // 3.2: the reach and the carry limit; the coin ledger shows a lens too heavy to fly
  await readLesson(page, "The Weight of Glass");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-about 8 times").check();
  await page.getByTestId("ws-reason-volume").check();
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-needed")).toContainText("6 kg carry limit");
  await page.getByTestId("ws-u-optics.aperture_diameter_m").fill("0.1");
  await expect(page.getByTestId("ws-carry-result")).toContainText("too heavy to fly", { timeout: 30_000 });
  await expect(page.getByTestId("ws-u-optics.aperture_diameter_m-value")).toContainText("100 mm");
  await page.getByTestId("ws-u-optics.aperture_diameter_m").fill("0.07");
  await expect(page.getByTestId("ws-carry-result")).toContainText("it can carry it", { timeout: 30_000 });
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-prediction-result")).toContainText("(right)");
  // thrift stars, backfilled to Chapter 3 (Zach, 2026-12-21): 4.76 kg of the chapter's 6 kg budget earns all three
  await expect(page.getByTestId("ws-thrift")).toContainText("★★★");
  await expect(page.getByTestId("ws-thrift")).toContainText("6 kg");
  await page.getByTestId("ws-debrief").getByTestId("ws-rules").locator("summary").click();
  await expect(page.getByTestId("ws-debrief").getByTestId("ws-rules")).toContainText("light through the glass");
  await axe(page);
  await lockWith(page);

  // 3.3: a longer focal length searches the sector more slowly
  await readLesson(page, "Wide or Narrow");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-up").check();
  await page.getByTestId("ws-reason-narrow-view").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-u-optics.focal_length_m").fill("0.2");
  await expect(page.getByTestId("ws-revisit-Steaming South")).toContainText(" s", { timeout: 30_000 });
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-prediction-result")).toContainText("(right)");
  await lockWith(page);

  // the Third Proving: both skies, within the carry limit; the step comparison speaks in dB when a reach runs off the sweep
  await expect(page.getByTestId("ws-position")).toContainText("The Third Proving");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-yes").check();
  await page.getByTestId("ws-reason-dry-is-easier").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 60_000 });
  await expect(page.getByTestId("ws-why")).toContainText("dB", { timeout: 60_000 });
  await lockWith(page);
  await expect(page.getByTestId("ws-chapter-end")).toContainText("Chapter 3 complete", { timeout: 30_000 });
  await expect(page.getByTestId("ws-chapter-end")).toContainText("Wider Glass · 70 mm");
  await expect(page.getByTestId("ws-chapter-thrift")).toContainText("Thrift stars: 9 of 9");
  const painting = page.getByTestId("ws-end-painting");                          // its end painting (art E3), not the map strip
  await expect(painting).toHaveAttribute("data-painting", "darkglass-end");
  await expect(painting.locator("img")).toHaveAttribute("data-loaded", "true");
  await expect(page.getByTestId("ws-end-map")).toHaveCount(0);
  await axe(page);
});

test("Chapter 3 on a phone: the map rings its places, the coin ledger fits the screen", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await afterChapterTwo(page);
  // the map rings Chapter 3's places: the Lensgrinder's bench in the Aerie and both skies of its Proving
  await page.getByTestId("ws-position").click();
  for (const id of ["aerie", "steaming-south", "frostmarch"]) await expect(page.getByTestId(`ws-world-here-${id}`)).toHaveCount(1);
  await page.getByTestId("ws-map-close").click();
  const pass = await page.evaluate(async () => {
    const save = JSON.parse(localStorage.getItem("wyrmsight.save.v1")!);
    const r = await fetch("api/wyrmsight/lock", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ save, puzzle: "ch3-p1-blur", answers: { spot: 123 }, prediction: "bigger", hints_used: 0 }) });
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify((await r.json()).save));
    localStorage.setItem("wyrmsight.lessons.v1", JSON.stringify(["ch3-l1-blur", "ch3-l2-weight"]));
    return r.ok;
  });
  expect(pass).toBe(true);
  await page.reload();
  await predictAndDesign(page, "about 8 times");
  await page.getByTestId("ws-u-optics.aperture_diameter_m").fill("0.07");
  const ledger = page.getByTestId("ws-coins");
  await expect(ledger).toBeVisible({ timeout: 30_000 });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  expect((await ledger.boundingBox())!.width).toBeLessThanOrEqual(390);
});

test("Chapter 1 UX: place in the header, Continue on the landing, look back from the map, a thin scene while working, keyboard, codex, trade study", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByTestId("landing-continue")).toHaveCount(0);                 // a newcomer is not offered Continue
  await fresh(page);

  // item 1: a phone header names the puzzle's number and title
  await expect(page.getByTestId("ws-position").locator(".ws-pos-short")).toBeVisible();
  await expect(page.getByTestId("ws-position").locator(".ws-pos-short")).toHaveText("Ch 1 · 1/3 · Can Heat Be Seen?");
  await expect(page.getByTestId("ws-position").locator(".ws-pos-long")).toBeHidden();       // the long form is for wide screens

  // item 3: the full scene on the brief (in 1.1, the chapter's title card), a thin strip once working
  await expect(page.getByTestId("ws-title-card")).toBeVisible();
  const tall = (await page.getByTestId("ws-title-card").boundingBox())!.height;
  await page.getByTestId("ws-to-predict").click();
  await expect(page.getByTestId("ws-backdrop")).toHaveAttribute("data-compact", "true");
  expect((await page.getByTestId("ws-backdrop").boundingBox())!.height).toBeLessThan(tall * 0.6);

  // item 4: Enter in the own-reason box commits; Enter in an answer box test-fires
  await page.getByLabel("Far Glow 8–12 µm").check();
  await page.getByTestId("ws-reason-own").fill("Warm things glow long.");
  await page.getByTestId("ws-reason-own").press("Enter");
  await expect(page.getByTestId("ws-work")).toBeVisible();
  await page.getByTestId("ws-answer-mwir-share").fill("1.5");
  await page.getByTestId("ws-answer-lwir-share").fill("27");
  await page.getByTestId("ws-answer-lwir-share").press("Enter");
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds");
  await page.getByTestId("ws-lock").click();
  await expect(page.getByTestId("ws-chapter-lesson")).toBeVisible();

  // the landing page now offers Continue at the right puzzle
  await page.goto("/");
  await expect(page.getByTestId("landing-continue")).toContainText("Chapter 1, Brightest Is Not Best");
  await page.getByTestId("landing-learn").click();
  await expect(page.getByTestId("ws-position").locator(".ws-pos-short")).toHaveText("Ch 1 · 2/3 · Brightest Is Not Best");

  // the skip link takes the focus past the header
  await page.keyboard.press("Tab");
  await expect(page.getByTestId("ws-skip")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("#ws-main")).toBeFocused();

  // through 1.2 and 1.3 to the First Proving
  await readLesson(page, "Reach, and the Whole Crystal");
  await predictAndDesign(page, "MWIR");
  await page.getByTestId("ws-u-band-MWIR").check();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 20_000 });
  await page.getByTestId("ws-lock").click();
  await readLesson(page, "When Rock and Drake Glow Alike");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-dawn").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-answer-hardest-hours-lo").fill("5.5");
  await page.getByTestId("ws-answer-hardest-hours-hi").fill("7");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds", { timeout: 20_000 });
  await page.getByTestId("ws-lock").click();
  await predictAndDesign(page, "LWIR");
  await page.getByTestId("ws-u-band-LWIR").check();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-attr-dusk")).toBeVisible({ timeout: 20_000 });

  // item 3: the reach-by-stage table fits a phone, numbers included
  const box = await page.getByTestId("ws-attr-dusk").locator("table").boundingBox();
  expect(box!.x + box!.width).toBeLessThanOrEqual(390);
  await page.getByTestId("ws-lock").click();

  // item 1: the header keeps naming Chapter 1 through the letter and the chapter's end
  await expect(page.getByTestId("ws-request")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("ws-position")).toContainText("Ch 1 · complete");
  await page.getByTestId("ws-request-continue").click();
  await expect(page.getByTestId("ws-chapter-end")).toBeVisible();
  await expect(page.getByTestId("ws-position")).not.toContainText("Chapter 2");

  // item 6: the trade study downloads from the chapter's end
  const dl = page.waitForEvent("download");
  await page.getByTestId("ws-trade-study").click();
  const file = await dl;
  expect(file.suggestedFilename()).toBe("wyrmsight-trade-study.md");
  const text = await (await import("node:fs/promises")).readFile((await file.path())!, "utf8");
  expect(text).toContain("The First Proving");
  expect(text).not.toMatch(/engine/i);

  // item 5: the copper drake's codex page opens from the chapter's end
  await page.getByTestId("ws-chapter-codex-copper-drake").click();
  await expect(page.getByTestId("ws-codex")).toContainText("Copper drake");
  await expect(page.getByTestId("ws-codex-bands")).toContainText("Far Glow");
  await expect(page.getByTestId("ws-codex")).not.toContainText(/engine|PLAN\.md/);
  await axe(page);
  await page.getByTestId("ws-codex-back").click();
  await expect(page.getByTestId("ws-chapter-end")).toBeVisible();
  await axe(page);
  await page.getByTestId("ws-chapter-continue").click();
  await expect(page.getByTestId("ws-position")).toContainText("Ch 2");

  // item 2: the map shows stars and opens a recap of a locked puzzle, as it was graded
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-map-stars-ch1-p1-heat-seen")).toContainText("3 of 3 stars");
  await expect(page.getByTestId("ws-map-codex-copper-drake")).toBeVisible();
  await page.getByTestId("ws-map-recap-ch1-p1-heat-seen").click();
  await expect(page.getByTestId("ws-recap")).toContainText("Can Heat Be Seen?");
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-ref-lwir-share")).toHaveText("26.7 %");
  await expect(page.getByTestId("ws-prediction-result")).toContainText("Warm things glow long");
  await axe(page);
  await page.getByTestId("ws-recap-back").click();
  await expect(page.getByTestId("ws-map")).toBeVisible();

  // the menu holds the codex and the trade study too
  await page.getByTestId("ws-menu").click();
  await expect(page.getByTestId("ws-menu-codex-copper-drake")).toBeVisible();
  await expect(page.getByTestId("ws-menu-trade-study")).toBeVisible();
});

test("art M: mentor portraits beside the name on briefs, lessons and the Prologue; none in a debrief; a missing one leaves the name", async ({ page, browser }) => {
  await newcomer(page);
  const artificer = page.getByTestId("ws-portrait-artificer");
  await expect(artificer).toHaveAttribute("alt", "Portrait of Master Artificer Wenna Orrel (Head of the guild)");
  await expect.poll(() => artificer.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
  await expect(artificer).toHaveAttribute("data-loaded", "true");

  await fresh(page);
  const line = page.getByTestId("ws-mentor");
  await expect(line).toHaveAttribute("data-mentor", "alchemist");
  await expect(line).toContainText("Alchemist Mirelle Quane");
  await expect(line).toContainText("Detectors");
  const img = page.getByTestId("ws-portrait-alchemist");
  await expect.poll(() => img.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
  // the brief's head shows the large portrait (its 3 px brass ring included): 144 px wide, 96 px on a phone
  expect((await img.boundingBox())!.width).toBeCloseTo(144, 0);
  await page.setViewportSize({ width: 390, height: 844 });
  const phone = (await img.boundingBox())!;
  expect(phone.width).toBeCloseTo(96, 0);
  expect(phone.height).toBeCloseTo(96, 0);

  // the debrief names no mentor, so it shows no portrait (only the brief's line, above it)
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.getByTestId("ws-to-predict").click();
  await page.getByLabel("Far Glow 8–12 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-answer-mwir-share").fill("1.43");
  await page.getByTestId("ws-answer-lwir-share").fill("26.7");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds");
  await expect(page.getByTestId("ws-debrief").locator(".ws-portrait")).toHaveCount(0);
  await axe(page);

  // the box is sized before the painting arrives: a portrait that never loads moves nothing, and a missing file
  // leaves the name alone, never a broken image
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  const p2 = await ctx.newPage();
  await p2.route("**/art/mentors/**", (r) => r.fulfill({ status: 404, body: "" }));
  await p2.goto("/?view=wyrmsight");
  await p2.evaluate(() => localStorage.setItem("wyrmsight.prologue.v1", JSON.stringify({ step: 2, done: true })));
  await p2.reload();
  await expect(p2.getByTestId("ws-mentor")).toContainText("Alchemist Mirelle Quane");
  await expect(p2.locator(".ws-portrait")).toHaveCount(0);
  await ctx.close();

  // reduced motion: the portrait is there at once, with no fade
  const calm = await browser.newContext({ viewport: { width: 1600, height: 1000 }, reducedMotion: "reduce" });
  const p3 = await calm.newPage();
  await p3.goto("/?view=wyrmsight");
  await p3.evaluate(() => localStorage.setItem("wyrmsight.prologue.v1", JSON.stringify({ step: 2, done: true })));
  await p3.reload();
  const t = await p3.getByTestId("ws-portrait-alchemist").evaluate((e) => getComputedStyle(e).transitionDuration);
  expect(t.split(",").every((d) => parseFloat(d) === 0)).toBe(true);
  await calm.close();
});

test("intro heads: a kicker, the title in the display face, a large portrait; Chapter 2 opens on its region of the map; past the brief the head shrinks", async ({ page }) => {
  test.setTimeout(120_000);
  // Chapter 1: the painted scene stands above, so the head has no map strip
  await fresh(page);
  const head = page.getByTestId("ws-intro");
  await expect(head.getByTestId("ws-intro-kicker")).toHaveText("Chapter 1 · Puzzle 1 of 3");
  await expect(head.getByTestId("ws-intro-map")).toHaveCount(0);
  const title = page.locator("#ws-title");
  expect(await title.evaluate((e) => getComputedStyle(e).fontFamily)).toContain("Wyrmsight Display");
  await expect.poll(() => page.evaluate(async () => { await document.fonts.ready; return document.fonts.check('600 34px "Wyrmsight Display"'); })).toBe(true);
  expect(await head.locator(".ws-mentor-name").evaluate((e) => getComputedStyle(e).fontFamily)).toContain("Wyrmsight Names");
  // past the brief: the smaller portrait, so the work starts high
  await page.getByTestId("ws-to-predict").click();
  await expect(head).toHaveClass(/ws-intro-compact/);
  expect((await page.getByTestId("ws-portrait-alchemist").boundingBox())!.width).toBeCloseTo(96, 0);

  // Chapter 2: the lesson opens on the painted Steaming South (art B2), named on a solid chip, so its head has no map strip
  await afterChapterOne(page);
  const lesson = page.getByTestId("ws-chapter-lesson");
  await expect(lesson.getByTestId("ws-intro-kicker")).toHaveText("Chapter 2 · Lesson");
  await expect(lesson.getByTestId("ws-intro-map")).toHaveCount(0);
  await expect(page.getByTestId("ws-backdrop-place")).toHaveText("The Steaming South");
  await expect(lesson.getByTestId("ws-portrait-weather-scholar")).toBeVisible();
  await settle(page);
  await axe(page);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await axe(page);
});

test("puzzle briefs: the header and the kicker count alike, the strip names the puzzle's own region, the lesson link sits on its own line", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await afterChapterOne(page);
  // lock 2.1 by the API and mark its lessons read, so 2.2's brief is up
  const ok = await page.evaluate(async () => {
    const save = JSON.parse(localStorage.getItem("wyrmsight.save.v1")!);
    const r = await fetch("api/wyrmsight/lock", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ save, puzzle: "ch2-p1-thirsty", hints_used: 0, candidate: { band: "MWIR" }, prediction: "MWIR" }) });
    if (!r.ok) return await r.text();
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify((await r.json()).save));
    localStorage.setItem("wyrmsight.lessons.v1", JSON.stringify(["ch2-l1-thirsty-air", "ch2-l2-fog"]));
    return "ok";
  });
  expect(ok).toBe("ok");
  await page.reload();
  const head = page.getByTestId("ws-intro");
  await expect(page.locator("#ws-title")).toHaveText("Valley Fog");
  // the Proving is not counted among the puzzles in either place (it was "2/4" over "Puzzle 2 of 3")
  await expect(page.getByTestId("ws-position").locator(".ws-pos-short")).toHaveText("Ch 2 · 2/3 · Valley Fog");
  await expect(head.getByTestId("ws-intro-kicker")).toHaveText("Chapter 2 · Puzzle 2 of 3");
  // the fog puzzle flies the Aerie's own air, in a valley below it: painted (art B4), so the head has no map strip and
  // the place's name sits on the painting's chip instead
  const scene = page.getByTestId("ws-backdrop");
  await expect(scene).toHaveAttribute("data-scene", "valley-fog");
  await expect(head.getByTestId("ws-intro-map")).toHaveCount(0);
  await expect(scene.getByTestId("ws-backdrop-place")).toHaveText("Valleys below the Aerie");
  // on the brief the valley starts clear and the fog rolls in over it
  await expect(scene.getByTestId("ws-fog")).toHaveAttribute("data-sky", "rolling");
  // the lesson link and the button never share a line or touch, on a phone
  const link = (await page.getByTestId("ws-reread-lesson").boundingBox())!;
  const btn = (await page.getByTestId("ws-to-predict").boundingBox())!;
  expect(btn.y).toBeGreaterThanOrEqual(link.y + link.height + 8);
  expect(link.x + link.width).toBeLessThanOrEqual(390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  // the story line and the task line no longer say the same thing twice
  await expect(page.getByTestId("ws-story")).not.toContainText("reach");
  await axe(page);

  // the work: the plot says how to read it, and the slate says the answer is a bare ratio
  await page.getByTestId("ws-to-predict").click();
  await expect(page.getByTestId("ws-pd-plot")).toBeVisible({ timeout: 30_000 });
  const howto = page.getByTestId("ws-pd-howto");
  await expect(howto).toContainText("How to read this plot");
  await expect(howto).toContainText("clear solid, fog dashed");
  await expect(howto).toContainText("follow the dot there straight down to the range axis");
  await expect(page.getByTestId("ws-ratio-unit")).toContainText("A plain number with no units");
  await expect(page.getByTestId("ws-answer-surviving-share")).toHaveAttribute("aria-describedby", "ws-ratio-unit");
  // at work the strip stays in the fog, the sky the reach is asked for, and its fog is fully in
  const fog = page.getByTestId("ws-fog");
  await expect(fog).toHaveAttribute("data-sky", "fog");
  await expect.poll(() => fog.evaluate((e) => getComputedStyle(e).opacity)).toBe("1");
  await axe(page);
});

test("art M: the Steaming South request shows the two mentors who speak for the guild", async ({ page }) => {
  await afterOneOne(page);
  // lock 1.2 and 1.3 by the API, then play the First Proving to its lock
  const ok = await page.evaluate(async () => {
    let save = JSON.parse(localStorage.getItem("wyrmsight.save.v1")!);
    for (const [pid, j] of [
      ["ch1-p2-brightest", { candidate: { band: "MWIR" }, prediction: "MWIR" }],
      ["ch1-p3-roosting", { candidate: { "site.local_hour": 6.0 }, answers: { "hardest-hours": [6.0, 6.2] }, prediction: "dawn" }],
    ] as [string, Record<string, unknown>][]) {
      const r = await fetch("api/wyrmsight/lock", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ save, puzzle: pid, hints_used: 0, ...j }) });
      if (!r.ok) return `${pid}: ${await r.text()}`;
      save = (await r.json()).save;
    }
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify(save));
    return "ok";
  });
  expect(ok).toBe("ok");
  await page.reload();
  await expect(page.getByTestId("ws-position")).toContainText("The First Proving");
  await expect(page.getByTestId("ws-portrait-wing-marshal")).toBeVisible();
  await predictAndDesign(page, "LWIR");
  await page.getByTestId("ws-u-band-LWIR").check();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds");
  await lockWith(page);
  const voices = page.getByTestId("ws-request-mentors");
  await expect(voices).toBeVisible({ timeout: 30_000 });
  await expect(voices.getByTestId("ws-portrait-weather-scholar")).toHaveAttribute("alt", "Portrait of Weather-Scholar Isaura Venn (Atmosphere)");
  await expect(voices.getByTestId("ws-portrait-alchemist")).toBeVisible();
  await axe(page);
});

test("art C1, U3 and D6: the Chapter 1 title card opens 1.1 and heads the map, story and lessons sit on parchment, the drake heads the landing page", async ({ page }) => {
  // D6 on the landing page, loaded and inside the viewport on a phone
  await page.goto("/");
  const hero = page.getByTestId("landing-drake");
  await expect(hero).toBeVisible();
  await expect.poll(() => hero.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
  await expect(hero).toHaveAttribute("alt", "");

  // C1: the opener sets the chapter's number and name as real text over the painting, on 1.1's brief only
  await fresh(page);
  const card = page.getByTestId("ws-title-card");
  await expect(card).toContainText("Chapter 1");
  await expect(card).toContainText("The Heat of Wyrms");
  await expect.poll(() => card.locator("img").evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
  // the story sits on parchment, in dark ink
  const story = page.getByTestId("ws-story");
  expect(await story.evaluate((e) => getComputedStyle(e).backgroundImage)).toContain("parchment-1024.webp");
  expect(await story.evaluate((e) => getComputedStyle(e).color)).toBe("rgb(43, 33, 22)");
  await axe(page);

  // the same painting heads Chapter 1 on the chapter map; Chapters 2 and 3 have their own (art C2, C3)
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-map-ch1").locator(".ws-map-chapter-art")).toHaveCount(1);
  await expect(page.getByTestId("ws-map-ch2").locator(".ws-map-chapter-art")).toHaveAttribute("src", /title-thirsty-sky/);
  await expect(page.getByTestId("ws-map-ch3").locator(".ws-map-chapter-art")).toHaveAttribute("src", /title-darkglass/);
  await page.getByTestId("ws-position").click();

  // a phone keeps the drake inside the title card's crop (it spans about 52%-90% across the painting)
  await page.setViewportSize({ width: 390, height: 844 });
  const shown = await card.locator("img").evaluate((i: HTMLImageElement) => {
    const box = i.getBoundingClientRect();
    const scale = Math.max(box.width / i.naturalWidth, box.height / i.naturalHeight);
    const pos = parseFloat(getComputedStyle(i).objectPosition.split(" ")[0]) / 100;
    const left = (i.naturalWidth * scale - box.width) * pos / scale;
    return { left: left / i.naturalWidth, right: (left + box.width / scale) / i.naturalWidth };
  });
  expect(shown.left).toBeLessThan(0.52);
  expect(shown.right).toBeGreaterThan(0.9);
  expect((await card.boundingBox())!.width).toBeLessThanOrEqual(390);
});

test("Menu: Restart this chapter asks first, then resets only the current chapter", async ({ page }) => {
  test.setTimeout(120_000);
  await fresh(page);
  // the Prologue has no Restart chapter item
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-open-prologue").click();
  await expect(page.getByTestId("ws-prologue")).toBeVisible();
  await page.getByTestId("ws-menu").click();
  await expect(page.getByTestId("ws-restart")).toBeVisible();
  await expect(page.getByTestId("ws-restart-chapter")).toHaveCount(0);
  await page.keyboard.press("Escape");

  // Chapter 1 done and two Chapter 2 puzzles locked
  const ok = await page.evaluate(async () => {
    const c = await (await fetch("api/wyrmsight/campaign")).json();
    let save = c.new_save;
    const steps: [string, Record<string, unknown>][] = [
      ["ch1-p1-heat-seen", { answers: { "mwir-share": 0.0143, "lwir-share": 0.267 }, prediction: "Far Glow 8–12 µm" }],
      ["ch1-p2-brightest", { candidate: { band: "MWIR" }, prediction: "MWIR" }],
      ["ch1-p3-roosting", { candidate: { "site.local_hour": 6.0 }, answers: { "hardest-hours": [6.0, 6.2] }, prediction: "dawn" }],
      ["ch1-proving", { candidate: { band: "LWIR" }, prediction: "LWIR" }],
      ["ch2-p1-thirsty", { candidate: { band: "MWIR" }, prediction: "MWIR" }],
      ["ch2-p2-fog", { answers: { "surviving-share": 0.19 } }],
    ];
    for (const [pid, j] of steps) {
      const r = await fetch("api/wyrmsight/lock", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ save, puzzle: pid, hints_used: 0, ...j }) });
      if (!r.ok) return `${pid}: ${await r.text()}`;
      save = (await r.json()).save;
    }
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify(save));
    // every chapter lesson read: a restart shows only the restarted chapter's again
    const lessons = c.chapters.flatMap((ch: { sequence: { kind: string; id: string }[] }) => ch.sequence.filter((x) => x.kind === "lesson").map((x) => x.id));
    localStorage.setItem("wyrmsight.lessons.v1", JSON.stringify(lessons));
    return "ok";
  });
  expect(ok).toBe("ok");
  await page.reload();
  const pos = page.getByTestId("ws-position");
  await expect(pos).toContainText("Chapter 2");
  await expect(pos).toContainText("3 of");

  // it asks first, says it touches this chapter only, and Cancel keeps everything
  await page.getByTestId("ws-menu").click();
  await expect(page.getByTestId("ws-restart-chapter")).toHaveText("Restart Chapter 2");
  await page.getByTestId("ws-restart-chapter").click();
  const ask = page.getByTestId("ws-confirm-restart-chapter");
  await expect(ask).toContainText("Restart Chapter 2?");
  await expect(page.getByTestId("ws-confirm-ch-ledger")).toHaveText("2 locked-in puzzles in this chapter, and their stars");
  await expect(page.getByTestId("ws-confirm-ch-later")).toHaveCount(0);
  await expect(page.getByTestId("ws-confirm-ch-keeps")).toContainText("Other chapters and your Prologue progress stay");
  await axe(page);
  await page.getByTestId("ws-confirm-ch-cancel").click();
  await expect(pos).toContainText("3 of");
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem("wyrmsight.save.v1")!).ledger.length)).toBe(6);

  // confirmed: back to the chapter's first puzzle (its lesson first), with Chapter 1's decisions untouched
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-restart-chapter").click();
  await page.getByTestId("ws-confirm-ch-yes").click();
  await expect(page.getByTestId("ws-save-note")).toHaveText("Chapter 2 restarted.");
  await expect(pos).toContainText("Chapter 2");
  await expect(pos).toContainText("1 of");
  await expect(page.getByTestId("ws-chapter-lesson")).toBeVisible();
  const kept = await page.evaluate(() => JSON.parse(localStorage.getItem("wyrmsight.save.v1")!).ledger.map((e: { puzzle: string }) => e.puzzle));
  expect(kept).toEqual(["ch1-p1-heat-seen", "ch1-p2-brightest", "ch1-p3-roosting", "ch1-proving"]);
  const read: string[] = await page.evaluate(() => JSON.parse(localStorage.getItem("wyrmsight.lessons.v1") ?? "[]"));
  expect(read.length).toBeGreaterThan(0);                                    // Chapter 1's lessons stay read
  expect(read.some((id) => id.startsWith("ch2"))).toBe(false);
  // and it survives a reload
  await page.reload();
  await expect(pos).toContainText("1 of");
  await expect(pos).toContainText("Chapter 2");
});

test("Chapter 2 region backdrops: the coast over its lessons and puzzles, both skies blended over the Second Proving, the valley under the fog", async ({ page }) => {
  test.setTimeout(120_000);
  await afterChapterOne(page);
  const backdrop = page.getByTestId("ws-backdrop");
  const art = backdrop.locator("img.ws-backdrop-art");
  const loaded = () => art.first().evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0);
  // 2.1's lesson: the Steaming South (art B2), with no dusk wash, named on a chip, not the map strip; the copper drake flies
  // across the scene (art D2), just in front of the fortress, wholly inside the strip
  await expect(page.getByTestId("ws-chapter-lesson")).toBeVisible();
  await expect(backdrop).toHaveAttribute("data-scene", "steaming-south");
  await expect(backdrop.locator(".ws-backdrop-sky")).toHaveCount(0);
  await expect(backdrop).toHaveAttribute("data-subject", "flying");
  const drake = page.getByTestId("ws-drake-flying");
  await expect.poll(() => drake.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
  await expect(drake).toHaveAttribute("alt", "");
  const strip = (await backdrop.boundingBox())!;
  const bird = (await drake.boundingBox())!;
  expect(bird.y).toBeGreaterThanOrEqual(strip.y);
  expect(bird.y + bird.height).toBeLessThanOrEqual(strip.y + strip.height + 1);
  expect(bird.x + bird.width).toBeLessThanOrEqual(strip.x + strip.width + 1);
  // drawn to scale: about 13 m across, just in front of the fortress's cliff, is about 10% of the painting's width
  expect(bird.width / strip.width).toBeGreaterThan(0.09);
  expect(bird.width / strip.width).toBeLessThan(0.11);
  await expect(page.getByTestId("ws-backdrop-place")).toHaveText("The Steaming South");
  await expect(page.getByTestId("ws-intro-map")).toHaveCount(0);
  await expect.poll(loaded).toBe(true);
  await page.getByTestId("ws-lesson-continue").click();
  await expect(page.getByTestId("ws-brief")).toBeVisible();
  // 2.1 opens the chapter, so its brief shows the title card (art C2) in place of the strip
  await expect(page.getByTestId("ws-title-card")).toHaveAttribute("data-card", "title-thirsty-sky");
  await expect(page.getByTestId("ws-title-card")).toContainText("The Thirsty Sky");
  await expect(backdrop).toHaveCount(0);
  // past the brief the strip thins as Chapter 1's does, and the chip drops to screen readers only
  await page.getByTestId("ws-to-predict").click();
  await expect(backdrop).toHaveAttribute("data-compact", "true");
  await expect(page.getByTestId("ws-backdrop-place")).toHaveClass(/ws-visually-hidden/);

  const lockTo = async (steps: [string, Record<string, unknown>][]) => {
    const ok = await page.evaluate(async (steps) => {
      let save = JSON.parse(localStorage.getItem("wyrmsight.save.v1")!);
      for (const [pid, j] of steps) {
        const r = await fetch("api/wyrmsight/lock", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ save, puzzle: pid, hints_used: 0, ...j }) });
        if (!r.ok) return `${pid}: ${await r.text()}`;
        save = (await r.json()).save;
      }
      localStorage.setItem("wyrmsight.save.v1", JSON.stringify(save));
      localStorage.setItem("wyrmsight.lessons.v1", JSON.stringify(["ch2-l1-thirsty-air", "ch2-l2-fog", "ch2-l3-path"]));
      return "ok";
    }, steps);
    expect(ok).toBe("ok");
    await page.reload();
  };
  // 2.2 Valley Fog leaves the coast for its own painting (art B4), the valleys below the Aerie
  await lockTo([["ch2-p1-thirsty", { candidate: { band: "MWIR" }, prediction: "MWIR" }]]);
  await expect(page.locator("#ws-title")).toHaveText("Valley Fog");
  await expect(backdrop).toHaveAttribute("data-scene", "valley-fog");
  await expect(page.getByTestId("ws-backdrop-place")).toHaveText("Valleys below the Aerie");
  // 2.3 is set on the coast again, up on the high patrol over the haze (art B5), still named the Steaming South
  await lockTo([["ch2-p2-fog", { answers: { "surviving-share": 0.19 } }]]);
  await expect(page.locator("#ws-title")).toHaveText("Climb Above It");
  await expect(backdrop).toHaveAttribute("data-scene", "high-patrol");
  await expect(art.first()).toHaveAttribute("data-file", "high-patrol");
  await expect(page.getByTestId("ws-backdrop-place")).toHaveText("The Steaming South");
  await expect(page.getByTestId("ws-intro-map")).toHaveCount(0);
  await expect.poll(loaded).toBe(true);
  await axe(page);
  // the Second Proving flies both skies: the Frostmarch (art B3) fades into the Steaming South across the strip
  await lockTo([["ch2-p3-climb", { candidate: { "geometry.sensor_altitude_m": 6000.0 }, prediction: "up" }]]);
  await expect(page.getByTestId("ws-position")).toContainText("The Second Proving");
  await expect(backdrop).toHaveAttribute("data-scene", "both-skies");
  await expect(art.first()).toHaveAttribute("data-file", "frostmarch");
  const blend = backdrop.locator("img.ws-backdrop-blend");
  await expect(blend).toHaveAttribute("data-file", "steaming-south");
  expect(await blend.evaluate((e) => getComputedStyle(e).maskImage || getComputedStyle(e).webkitMaskImage)).toContain("linear-gradient");
  await expect.poll(() => blend.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
  await expect(page.getByTestId("ws-backdrop-place")).toHaveText("Frostmarch · Steaming South");
  await expect(page.getByTestId("ws-intro-map")).toHaveCount(0);
  await expect.poll(loaded).toBe(true);
  await axe(page);
  // on a phone the painting fits the width and the chip stays inside it
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  const box = (await backdrop.boundingBox())!, chip = (await page.getByTestId("ws-backdrop-place").boundingBox())!;
  expect(chip.x).toBeGreaterThanOrEqual(box.x);
  expect(chip.x + chip.width).toBeLessThanOrEqual(box.x + box.width);
  await axe(page);
});

/** A player who has locked the first n decisions of Chapters 1 and 2 (seeded through the API). */
const SWEEP_LOCKS: [string, Record<string, unknown>][] = [
  ["ch1-p1-heat-seen", { answers: { "mwir-share": 0.0143, "lwir-share": 0.267 }, prediction: "Far Glow 8–12 µm" }],
  ["ch1-p2-brightest", { candidate: { band: "MWIR" }, prediction: "MWIR" }],
  ["ch1-p3-roosting", { candidate: { "site.local_hour": 6.0 }, answers: { "hardest-hours": [6.0, 6.2] }, prediction: "dawn" }],
  ["ch1-proving", { candidate: { band: "LWIR" }, prediction: "LWIR" }],
  ["ch2-p1-thirsty", { candidate: { band: "MWIR" }, prediction: "MWIR" }],
  ["ch2-p2-fog", { answers: { "surviving-share": 0.19 } }],
  ["ch2-p3-climb", { candidate: { "geometry.sensor_altitude_m": 6000.0 }, prediction: "up" }],
];
async function lockedThrough(page: Page, n: number) {
  await fresh(page);
  const ok = await page.evaluate(async (steps) => {
    const c = await (await fetch("api/wyrmsight/campaign")).json();
    let save = c.new_save;
    for (const [pid, j] of steps) {
      const r = await fetch("api/wyrmsight/lock", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ save, puzzle: pid, hints_used: 0, ...j }) });
      if (!r.ok) return `${pid}: ${await r.text()}`;
      save = (await r.json()).save;
    }
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify(save));
    localStorage.setItem("wyrmsight.lessons.v1", JSON.stringify(["ch1-l1-reach", "ch1-l2-crossover", "ch2-l1-thirsty-air", "ch2-l2-fog", "ch2-l3-path"]));
    return "ok";
  }, SWEEP_LOCKS.slice(0, n));
  expect(ok).toBe("ok");
  await page.reload();
}

test("wording sweep (Prologue, Chapters 1 and 2): no answer before the estimate holds, guild words, plot guides, plain formatting", async ({ page }) => {
  test.setTimeout(240_000);

  // Prologue: the plot's note counts its curves, and the lesson's table says the story bodies are left to work out
  await newcomer(page);
  await expect(page.getByTestId("ws-prologue")).toContainText("kelvin count up");
  await expect(page.getByTestId("ws-spectrum-lesson-2")).toContainText("the story bodies are yours to work out");
  await expect(page.getByTestId("ws-spectrum-lesson-2")).not.toContainText("all three reach 1");

  // 1.1: plain words on the slate; a wrong prediction and a missed estimate give nothing away
  await fresh(page);
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-Middle Glow 3–5 µm").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-board")).toContainText("Share of a 305 K drake's heat-light in the Middle Glow (3–5 µm)");
  await expect(page.getByTestId("ws-board")).not.toContainText("blackbody");
  await page.getByTestId("ws-answer-mwir-share").fill("1.43");
  await page.getByTestId("ws-answer-lwir-share").fill("10");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("Not yet");
  await expect(page.getByTestId("ws-prediction-result")).toContainText("Hidden until your estimate holds");
  await expect(page.locator(".ws-misconception")).toHaveCount(0);                // it names the Far Glow
  await expect(page.getByTestId("ws-debrief")).not.toContainText("9.5 µm");
  await page.getByTestId("ws-revise").click();
  await page.getByTestId("ws-answer-lwir-share").fill("26.7");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds");
  await expect(page.locator(".ws-misconception")).toContainText("peaks near 9.5 µm");

  // 1.2: the reasons speak in glow-colours, and the reach plot says how to read it
  await lockedThrough(page, 1);
  await page.getByTestId("ws-to-predict").click();
  await expect(page.getByTestId("ws-predict")).not.toContainText(/MWIR|LWIR/);
  await page.getByTestId("ws-predict-LWIR").check();
  await page.getByTestId("ws-reason-more-glow").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-u-band-LWIR").check();
  await expect(page.getByTestId("ws-reach-howto")).toContainText("How to read this plot");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-reason-note")).toContainText("the Middle Glow sees the drake further");
  await expect(page.getByTestId("ws-debrief")).not.toContainText(/MWIR|LWIR/);

  // 1.3: the day-and-night explainer its debrief names now shows, folded under Real physics
  await lockedThrough(page, 2);
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-dawn").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-answer-hardest-hours-lo").fill("5.5");
  await page.getByTestId("ws-answer-hardest-hours-hi").fill("7");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-explain-diurnal")).toContainText("Real physics: Diurnal temperatures and thermal crossover");

  // the First Proving: a plain brief; the breakdown reads one decimal with a true minus, and no stacked brackets
  await lockedThrough(page, 3);
  await expect(page.getByTestId("ws-brief")).not.toContainText("write down why");
  await predictAndDesign(page, "LWIR");
  await page.getByTestId("ws-u-band-LWIR").check();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-attr-dusk")).toContainText("The biggest part, −33.9 km, is the drake's heat-mark", { timeout: 30_000 });
  await expect(page.getByTestId("ws-attr-dusk")).not.toContainText("-0.0672");
  await lockWith(page);
  await expect(page.getByTestId("ws-request-pass")).toContainText("The breakdown below shows how much reach the wet air costs", { timeout: 30_000 });
  await page.getByTestId("ws-request-continue").click();
  await expect(page.getByTestId("ws-chapter-end")).toContainText("Brightest Is Not Best · Middle Glow ★★★");
  await expect(page.getByLabel("3 of 3 stars").first()).toBeVisible();

  // 2.1: the needed line names the step; the breakdown calls the drake a drake
  await lockedThrough(page, 4);
  await expect(page.getByTestId("ws-needed")).toContainText("at least 17.5 km at the Steaming South step");
  await predictAndDesign(page, "MWIR");
  await page.getByTestId("ws-u-band-MWIR").check();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-why")).toContainText("the sky behind the drake", { timeout: 30_000 });
  await expect(page.getByTestId("ws-why")).not.toContainText("dragon");

  // 2.2: a missed estimate does not show both reaches in a breakdown; a held one does
  await lockedThrough(page, 5);
  await page.getByTestId("ws-to-predict").click();
  await expect(page.getByTestId("ws-pd-plot")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("ws-answer-surviving-share").fill("0.5");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("Not yet", { timeout: 30_000 });
  await expect(page.getByTestId("ws-why")).toHaveCount(0);
  await expect(page.locator("body")).not.toContainText("28.0");
  await page.getByTestId("ws-revise").click();
  await page.getByTestId("ws-answer-surviving-share").fill("0.19");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-why")).toContainText("28.0", { timeout: 30_000 });

  // the Second Proving: nothing to set, so the bench names the locked choices that go up
  await lockedThrough(page, 7);
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-yes").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-locked-choices")).toContainText("Middle Glow, locked in The Thirsty Sky");
  await expect(page.getByTestId("ws-locked-choices")).toContainText("6000 m, locked in Climb Above It");
  await axe(page);
});

test("Chapter 3 sweep: the Lensgrinder's workshop and the high patrol, guild labels, 3.1's misconception, a Proving that names what it tests", async ({ page }) => {
  test.setTimeout(240_000);
  await afterChapterTwo(page);
  const scene = page.getByTestId("ws-backdrop");
  const art = scene.locator("img.ws-backdrop-art");
  const loaded = () => art.first().evaluate((e: HTMLImageElement) => e.complete && e.naturalWidth > 0);

  // the lesson and 3.1 sit at the Lensgrinder's bench (art B6), named on the chip; no map strip in the head
  await expect(page.getByTestId("ws-chapter-lesson")).toContainText("The Blur of Light");
  await expect(scene).toHaveAttribute("data-scene", "workshop");
  await expect(scene).toHaveAttribute("data-subject", "");                      // indoors: no drake in the workshop
  await expect(art.first()).toHaveAttribute("data-file", "workshop");
  await expect(page.getByTestId("ws-backdrop-place")).toHaveText("The Lensgrinder's workshop");
  await expect(page.getByTestId("ws-intro-map")).toHaveCount(0);
  await expect.poll(loaded).toBe(true);
  await axe(page);
  await page.getByTestId("ws-lesson-continue").click();
  await expect(page.getByTestId("ws-brief")).toBeVisible();
  // 3.1 opens the chapter, so its brief shows the title card (art C3) in place of the strip
  const card = page.getByTestId("ws-title-card");
  await expect(card).toHaveAttribute("data-card", "title-darkglass");
  await expect(card).toContainText("Darkglass");
  await expect.poll(() => card.locator("img").evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
  await expect(scene).toHaveCount(0);
  await axe(page);
  // on a phone the crop keeps both the raised lens (about 13%-20% across) and his face (about 57%-72%)
  await page.setViewportSize({ width: 390, height: 844 });
  const shown = await card.locator("img").evaluate((i: HTMLImageElement) => {
    const box = i.getBoundingClientRect();
    const scale = Math.max(box.width / i.naturalWidth, box.height / i.naturalHeight);
    const pos = parseFloat(getComputedStyle(i).objectPosition.split(" ")[0]) / 100;
    const left = (i.naturalWidth * scale - box.width) * pos / scale;
    return { left: left / i.naturalWidth, right: (left + box.width / scale) / i.naturalWidth };
  });
  expect(shown.left).toBeLessThan(0.13);
  expect(shown.right).toBeGreaterThan(0.72);
  await page.setViewportSize({ width: 1600, height: 1000 });
  // the story sets the scene; the task is the brief's alone
  await expect(page.getByTestId("ws-story")).not.toContainText("crystal grain");

  // 3.1: a wrong "smaller" with a held estimate gets the misconception
  await page.getByTestId("ws-to-predict").click();
  await expect(scene).toHaveAttribute("data-compact", "true");
  await page.getByTestId("ws-predict-smaller").check();
  await page.getByTestId("ws-reason-tiny-light").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-answer-spot").fill("123");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds", { timeout: 30_000 });
  await expect(page.locator(".ws-misconception")).toContainText("about eight crystal grains wide");
  await lockWith(page);
  await expect(page.getByTestId("ws-request")).toContainText("Night raids begin", { timeout: 60_000 });
  await page.getByTestId("ws-request-continue").click();

  // 3.2: the Quartermaster in guild words, the slider says lens width, the glass flies on the high patrol
  await expect(page.getByTestId("ws-chapter-lesson")).toContainText("The Weight of Glass");
  await expect(scene).toHaveAttribute("data-scene", "workshop");
  await expect(page.getByTestId("ws-chapter-lesson")).toContainText("Weight, power and coin");
  await page.getByTestId("ws-lesson-continue").click();
  await expect(scene).toHaveAttribute("data-scene", "high-patrol");
  await expect(page.getByTestId("ws-backdrop-place")).toHaveText("The Steaming South");
  await expect(scene).toHaveAttribute("data-subject", "flying");                // out on patrol, the drake flies
  await expect(page.getByTestId("ws-story")).not.toContainText("sees further");
  await predictAndDesign(page, "about 8 times");
  await expect(page.getByTestId("ws-design")).toContainText("Lens width");
  await expect(page.getByTestId("ws-design")).not.toContainText("Eye of the lens");
  await page.getByTestId("ws-u-optics.aperture_diameter_m").fill("0.07");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await lockWith(page);

  // 3.3: the story keeps the prediction's answer to itself; the slider says focal length, never "reach"
  await expect(page.getByTestId("ws-chapter-lesson")).toContainText("Steadiness and the sky-sweep");
  await page.getByTestId("ws-lesson-continue").click();
  await expect(page.getByTestId("ws-story")).not.toContainText("faster search");
  await predictAndDesign(page, "up");
  await expect(page.getByTestId("ws-design")).toContainText("Focal length");
  await expect(page.getByTestId("ws-design")).not.toContainText("Reach of the lens");
  await page.getByTestId("ws-u-optics.focal_length_m").fill("0.2");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await lockWith(page);

  // the Third Proving: both skies, and its bench names all four locked choices it tests, with what each one sets
  await expect(page.getByTestId("ws-position")).toContainText("The Third Proving");
  await expect(scene).toHaveAttribute("data-scene", "both-skies");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-yes").check();
  await page.getByTestId("ws-reason-dry-is-easier").check();
  await page.getByTestId("ws-commit").click();
  const locked = page.getByTestId("ws-locked-choices");
  await expect(locked).toContainText("Glow-colour: Middle Glow, locked in The Thirsty Sky");
  await expect(locked).toContainText("Patrol altitude: 6000 m, locked in Climb Above It");
  await expect(locked).toContainText("Lens width: 70 mm, locked in Wider Glass");
  await expect(locked).toContainText("Focal length: 200 mm, locked in Wide or Narrow");
  await axe(page);

  // on a phone: nothing runs off the side, and the coin ledger keeps each weight on one line
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await axe(page);
});

async function afterChapterThree(page: Page) {
  await fresh(page);
  const ok = await page.evaluate(async () => {
    const c = await (await fetch("api/wyrmsight/campaign")).json();
    let save = c.new_save;
    const steps: [string, Record<string, unknown>][] = [
      ["ch1-p1-heat-seen", { answers: { "mwir-share": 0.0143, "lwir-share": 0.267 }, prediction: "Far Glow 8–12 µm" }],
      ["ch1-p2-brightest", { candidate: { band: "MWIR" }, prediction: "MWIR" }],
      ["ch1-p3-roosting", { candidate: { "site.local_hour": 6.0 }, answers: { "hardest-hours": [6.0, 6.2] }, prediction: "dawn" }],
      ["ch1-proving", { candidate: { band: "LWIR" }, prediction: "LWIR" }],
      ["ch2-p1-thirsty", { candidate: { band: "MWIR" }, prediction: "MWIR" }],
      ["ch2-p2-fog", { answers: { "surviving-share": 0.19 } }],
      ["ch2-p3-climb", { candidate: { "geometry.sensor_altitude_m": 6000.0 }, prediction: "up" }],
      ["ch2-proving", { prediction: "yes" }],
      ["ch3-p1-blur", { answers: { spot: 123 }, prediction: "bigger" }],
      ["ch3-p2-aperture", { candidate: { "optics.aperture_diameter_m": 0.07 }, prediction: "about 8 times" }],
      ["ch3-p3-focal", { candidate: { "optics.focal_length_m": 0.2 }, prediction: "up" }],
      ["ch3-proving", { prediction: "yes" }],
    ];
    for (const [pid, j] of steps) {
      const r = await fetch("api/wyrmsight/lock", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ save, puzzle: pid, hints_used: 0, ...j }) });
      if (!r.ok) return `${pid}: ${await r.text()}`;
      save = (await r.json()).save;
    }
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify(save));
    return "ok";
  });
  expect(ok).toBe("ok");
  await page.reload();
  await expect(page.getByTestId("ws-position")).toContainText("Chapter 4");
}

test("Chapter 4: the crystal cup, the scout's warming lattice, the long patrols, cold enough, reading while drinking, the Ember wyrm, the Fourth Proving", async ({ page }) => {
  test.setTimeout(300_000);
  await afterChapterThree(page);

  // 4.1: the cup's fill time from the crystal's data sheet; the numbers read in full, as the card writes them
  // the lessons are taught at the Alchemist's crystal-works (art B8), indoors, so no drake; 4.1 itself is set on the coast
  const scene = page.getByTestId("ws-backdrop");
  await expect(scene).toHaveAttribute("data-scene", "crystal-works");
  await expect(scene).toHaveAttribute("data-subject", "");
  await expect(scene.locator("img").first()).toHaveAttribute("data-loaded", "true");
  await expect(page.getByTestId("ws-backdrop-place")).toHaveText("The Alchemist's crystal-works");
  await expect(page.getByTestId("ws-intro-map")).toHaveCount(0);
  await axe(page);
  await readLesson(page, "The Crystal Cup");
  await expect(scene).toHaveCount(0);
  await expect(page.getByTestId("ws-intro-place")).toHaveText("The Steaming South");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-no").check();
  await page.getByTestId("ws-reason-middle-glow-trickle").check();
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-spec-sheet")).toContainText("The crystal's data sheet");
  await expect(page.getByTestId("ws-spec-detector.full_well_e")).toContainText("10 000 000");
  await expect(page.getByTestId("ws-spec-background_e_per_ms")).toContainText("396 200");
  await page.getByTestId("ws-answer-fill").fill("25");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-prediction-result")).toContainText("(right)");
  await axe(page);
  await lockWith(page);

  // 4.2: the scout drake can't lift the frost engine; the warming lattice fits and meets the near watch's reach
  await expect(page.getByTestId("ws-chapter-lesson")).toBeVisible({ timeout: 90_000 });   // the lock re-runs the Provings
  await readLesson(page, "Two Kinds of Crystal");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-uncooled").check();
  await page.getByTestId("ws-reason-weight-decides").check();
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-needed")).toContainText("scout drake's 3.5 kg carry limit");
  await page.getByTestId("ws-u-crystal-cooled").check();
  await expect(page.getByTestId("ws-carry-result")).toContainText("too heavy to fly", { timeout: 30_000 });
  await expect(page.getByTestId("ws-carry")).toContainText("scout drake's");
  await page.getByTestId("ws-u-crystal-uncooled").check();
  await expect(page.getByTestId("ws-carry-result")).toContainText("it can carry it", { timeout: 30_000 });
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await axe(page);
  await lockWith(page);

  // the long patrols fire on 4.2: the fuel is weighed on the Third Proving and still fits; nothing to split by stage
  const request = page.getByTestId("ws-request");
  await expect(request).toContainText("The long patrols begin", { timeout: 60_000 });
  await expect(page.getByTestId("ws-request-pass")).toHaveCount(1);
  await expect(request).not.toContainText("dB");
  await axe(page);
  await page.getByTestId("ws-request-continue").click();

  // 4.3: the warmest crystal that keeps the reach; the ledger now counts the boiler's fuel
  await expect(page.getByTestId("ws-chapter-lesson")).toBeVisible({ timeout: 90_000 });   // the lock re-runs the Provings
  await readLesson(page, "Cold Enough");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-down").check();
  await page.getByTestId("ws-reason-dark-fills-cup").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-u-detector.temperature_k").fill("85");
  await expect(page.getByTestId("ws-coins")).toContainText("the boiler's fuel", { timeout: 30_000 });
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 60_000 });
  await expect(page.getByTestId("ws-thrift")).toContainText("★★★");
  await lockWith(page);

  // 4.4: read while drinking, in guild words
  await expect(page.getByTestId("ws-chapter-lesson")).toBeVisible({ timeout: 90_000 });   // the lock re-runs the Provings
  await readLesson(page, "Reading the Crystal");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-iwr").check();
  await page.getByTestId("ws-reason-overlap").check();
  await page.getByTestId("ws-commit").click();
  await expect(page.getByTestId("ws-design")).toContainText("Read while drinking");
  await page.getByTestId("ws-u-readout.mode-iwr").check();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 60_000 });
  await lockWith(page);

  // 4.5: the Middle Glow catches the breath; the copper drake carries the glass
  await expect(page.getByTestId("ws-chapter-lesson")).toBeVisible({ timeout: 90_000 });   // the lock re-runs the Provings
  await readLesson(page, "The Glow of Hot Gas");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-MWIR").check();
  await page.getByTestId("ws-reason-breath-colours").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-u-band-MWIR").check();
  await expect(page.getByTestId("ws-carry")).toContainText("copper drake's", { timeout: 30_000 });
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 60_000 });
  await lockWith(page);

  // the Fourth Proving: both skies, day and night, the Ember wyrm, no overflow, the fuel on the saddle
  await expect(page.getByTestId("ws-position")).toContainText("The Fourth Proving", { timeout: 90_000 });
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-yes").check();
  await page.getByTestId("ws-reason-each-held").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 90_000 });
  await lockWith(page);
  await expect(page.getByTestId("ws-chapter-end")).toContainText("Chapter 4 complete", { timeout: 30_000 });
  await expect(page.getByTestId("ws-chapter-end")).toContainText("Cold Enough · 85 K");
  await expect(page.getByTestId("ws-chapter-end")).toContainText("Read while drinking");
  await expect(page.getByTestId("ws-chapter-thrift")).toContainText("Thrift stars: 9 of 9");
  await expect(page.getByTestId("ws-end-map")).toHaveAttribute("data-place", "Frostmarch · Steaming South");
  await expect(page.getByTestId("ws-end-map").getByTestId("ws-intro-map")).toBeVisible();      // no end painting yet: the map strip
  await axe(page);
});

/** No sideways scroll at the current width. */
async function noOverflow(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
}

test("Side quest, The High Aeries: locked before the Second Proving, then its own glass from lesson to Proving, and home again", async ({ page }) => {
  test.setTimeout(240_000);
  // before the Second Proving the map lists it, says what opens it, and offers no way in
  await fresh(page);
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-map-quests")).toContainText("nothing you lock there changes your main design");
  await expect(page.getByTestId("ws-map-unlock-sq-aeries")).toContainText("The Second Proving");
  await expect(page.getByTestId("ws-map-go-sq-aeries")).toHaveCount(0);
  await axe(page);

  // after it: leave 3.1 mid-way for the quest
  await afterChapterTwo(page);
  await readLesson(page, "The Blur of Light");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-bigger").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-answer-spot").fill("111");
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-map-unlock-sq-aeries")).toHaveCount(0);
  await expect(page.getByTestId("ws-map")).not.toContainText("101");
  await page.getByTestId("ws-map-go-sq-aeries").click();

  // the thin-air lesson and the valley look
  await expect(page.getByTestId("ws-intro-kicker")).toHaveText("Side quest · Lesson");
  await expect(page.getByTestId("ws-intro-place")).toHaveText("The High Aeries");
  // the strip never runs past the map's edge
  const strip = (await page.getByTestId("ws-intro-map").boundingBox())!;
  const art = (await page.getByTestId("ws-intro-map").locator("img").boundingBox())!;
  expect(art.x + art.width).toBeGreaterThanOrEqual(strip.x + strip.width);
  await axe(page);
  await readLesson(page, "Thin Air");
  await expect(page.getByTestId("ws-position")).toContainText("Side quest: The High Aeries · Puzzle 1 of 3 · High Pass, Low Valley");
  await page.getByTestId("ws-to-predict").click();
  await expect(page.getByTestId("ws-pd-plot")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("ws-answer-valley-share").fill("1");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).not.toContainText("The estimate holds", { timeout: 30_000 });
  await page.getByTestId("ws-revise").click();
  await page.getByTestId("ws-answer-valley-share").fill("0.71");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The estimate holds", { timeout: 30_000 });
  await axe(page);
  await lockWith(page);

  // the glow-colour: the Far Glow falls short, the Middle Glow holds
  await readLesson(page, "What Each Glow-Colour Loses");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-MWIR").check();
  await page.getByTestId("ws-reason-most-to-gain").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-u-band-LWIR").check();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("ws-debrief")).not.toContainText("The design holds");
  await page.getByTestId("ws-revise").click();
  await page.getByTestId("ws-u-band-MWIR").check();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await expect(page.getByTestId("ws-prediction-result")).toContainText("(right)");
  await axe(page);
  await lockWith(page);

  // the watch floor
  await expect(page.locator("#ws-title")).toHaveText("The Watch Floor");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-up").check();
  await page.getByTestId("ws-reason-leaves-thick-air").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-u-geometry.source_altitude_m").fill("3000");
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 30_000 });
  await axe(page);
  await lockWith(page);

  // the Proving flies the quest's own two choices
  await expect(page.getByTestId("ws-position")).toContainText("Above the Weather");
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-yes").check();
  await page.getByTestId("ws-reason-weather-is-below").check();
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 60_000 });
  await lockWith(page);

  // no change request; its own ending; then home to 3.1, as it was left
  const end = page.getByTestId("ws-chapter-end");
  await expect(end).toContainText("Side quest complete: The High Aeries", { timeout: 30_000 });
  await expect(end.getByTestId("ws-outro")).toContainText("Above the Weather");
  await axe(page);
  await page.getByTestId("ws-chapter-continue").click();
  await expect(page.getByTestId("ws-position")).toContainText("Chapter 3");
  await expect(page.getByTestId("ws-answer-spot")).toHaveValue("111");
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-map-sq-aeries").getByRole("img", { name: "Proving passed" })).toBeVisible();
  await expect(page.getByTestId("ws-map-go-sq-aeries")).toHaveCount(0);
  await axe(page);
});

test("Side quest on a phone: offered at Chapter 2's end, fits the screen, and leaving it keeps both puzzles", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await afterChapterTwo(page);
  // take the Second Proving again in the browser, for the chapter's end
  await page.evaluate(() => {
    const save = JSON.parse(localStorage.getItem("wyrmsight.save.v1")!);
    save.ledger = save.ledger.filter((e: { puzzle: string }) => e.puzzle !== "ch2-proving");
    save.position = { chapter: 2, puzzle: "ch2-proving", state: "brief" };
    localStorage.setItem("wyrmsight.save.v1", JSON.stringify(save));
  });
  await page.reload();
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-predict-yes").check();
  await giveReason(page);
  await page.getByTestId("ws-commit").click();
  await page.getByTestId("ws-fire").click();
  await expect(page.getByTestId("ws-debrief")).toContainText("The design holds", { timeout: 60_000 });
  await lockWith(page);
  await expect(page.getByTestId("ws-quest-offer-sq-aeries")).toContainText("A side quest has opened: The High Aeries.", { timeout: 60_000 });
  await noOverflow(page);
  await axe(page);
  await page.getByTestId("ws-quest-go-sq-aeries").click();
  await readLesson(page, "Thin Air");
  await expect(page.getByTestId("ws-position").locator(".ws-pos-short")).toHaveText("Quest · 1/3 · High Pass, Low Valley");
  await noOverflow(page);
  await page.getByTestId("ws-to-predict").click();
  await page.getByTestId("ws-answer-valley-share").fill("0.7");
  await noOverflow(page);

  // the map rings the fort, and leads back to the main campaign; the quest waits as it was left
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-world-here-high-aeries")).toHaveCount(1);
  // every name chip sits whole inside the phone's crop of the map
  const frame = (await page.locator(".ws-world-frame").boundingBox())!;
  for (const chip of await page.locator(".ws-world-label").all()) {
    const b = (await chip.boundingBox())!;
    expect(b.x).toBeGreaterThanOrEqual(frame.x);
    expect(b.x + b.width).toBeLessThanOrEqual(frame.x + frame.width);
  }
  await noOverflow(page);
  await axe(page);
  await page.getByTestId("ws-map-leave-quest").click();
  await expect(page.getByTestId("ws-position")).toContainText("Chapter 3");
  await page.getByTestId("ws-position").click();
  await page.getByTestId("ws-map-go-sq-aeries").click();
  await expect(page.getByTestId("ws-answer-valley-share")).toHaveValue("0.7");
});

/** What a player who knows the answers does on each puzzle: the prediction, the slate, the design. */
const PLAY: Record<string, { predict?: string; answers?: Record<string, string>; choose?: Record<string, string>; set?: Record<string, string> }> = {
  "ch1-p1-heat-seen": { predict: "Far Glow 8–12 µm", answers: { "mwir-share": "1.43", "lwir-share": "26.7" } },
  "ch1-p2-brightest": { predict: "MWIR", choose: { band: "MWIR" } },
  "ch1-p3-roosting": { predict: "dawn", answers: { "hardest-hours-lo": "6.0", "hardest-hours-hi": "6.2" }, set: { "site.local_hour": "6" } },
  "ch1-proving": { predict: "LWIR", choose: { band: "LWIR" } },
  "ch2-p1-thirsty": { predict: "MWIR", choose: { band: "MWIR" } },
  "ch2-p2-fog": { answers: { "surviving-share": "0.17" } },
  "ch2-p3-climb": { predict: "up", set: { "geometry.sensor_altitude_m": "6000" } },
  "ch2-proving": { predict: "yes" },
  "ch3-p1-blur": { predict: "bigger", answers: { spot: "123" } },
  "ch3-p2-aperture": { predict: "about 8 times", set: { "optics.aperture_diameter_m": "0.07" } },
  "ch3-p3-focal": { predict: "up", set: { "optics.focal_length_m": "0.2" } },
  "ch3-proving": { predict: "yes" },
  "ch4-p1-cup": { predict: "no", answers: { fill: "25" } },
  "ch4-p2-frost": { predict: "uncooled", choose: { crystal: "uncooled" } },
  "ch4-p3-cold": { predict: "down", set: { "detector.temperature_k": "85" } },
  "ch4-p4-readout": { predict: "iwr", choose: { "readout.mode": "iwr" } },
  "ch4-p5-ember": { predict: "MWIR", choose: { band: "MWIR" } },
  "ch4-proving": { predict: "yes" },
  "sq-aeries-p1-thin-air": { answers: { "valley-share": "0.71" } },
  "sq-aeries-p2-colour": { predict: "MWIR", choose: { band: "MWIR" } },
  "sq-aeries-p3-floor": { predict: "up", set: { "geometry.source_altitude_m": "3000" } },
  "sq-aeries-proving": { predict: "yes" },
};

/** Play on from wherever the game is, only through its own buttons, until ``stop`` is the screen; returns the screens met. */
async function playOn(page: Page, stop: (screen: string) => boolean): Promise<string[]> {
  const seen: string[] = [];
  const screen = page.getByTestId("ws-screen");
  for (let i = 0; i < 80; i++) {
    await expect(page.getByTestId("ws-puzzle-loading")).toHaveCount(0, { timeout: 30_000 });
    const at = (await screen.getAttribute("data-screen"))!;
    expect(at, "a dead end").not.toBe("not-yet");
    if (seen[seen.length - 1] !== at) seen.push(at);
    if (stop(at)) return seen;
    if (at === "prologue") await page.getByTestId("ws-next").or(page.getByTestId("ws-begin")).click();
    else if (at.startsWith("lesson-")) await page.getByTestId("ws-lesson-continue").click();
    else if (at === "requests") await page.getByTestId("ws-request-continue").click();
    else if (at.startsWith("end-")) await page.getByTestId("ws-chapter-continue").click();
    else if (at.startsWith("story-")) await page.getByTestId("ws-story-next").click();
    else {
      const pid = at.replace("puzzle-", ""), how = PLAY[pid];
      expect(how, at).toBeTruthy();
      await page.getByTestId("ws-to-predict").click();
      if (how.predict) {
        await page.getByTestId(`ws-predict-${how.predict}`).check();
        await giveReason(page);
        await page.getByTestId("ws-commit").click();
      }
      for (const [id, v] of Object.entries(how.choose ?? {})) await page.getByTestId(`ws-u-${id}-${v}`).check();
      for (const [id, v] of Object.entries(how.set ?? {})) await page.getByTestId(`ws-u-${id}`).fill(v);
      for (const [id, v] of Object.entries(how.answers ?? {})) await page.getByTestId(`ws-answer-${id}`).fill(v);
      await page.getByTestId("ws-fire").click();
      await expect(page.getByTestId("ws-debrief").locator("xpath=self::*[contains(@class,'pass')]"), pid).toBeVisible({ timeout: 90_000 });
      await page.getByTestId("ws-lock").click();
    }
    await expect(screen, `stuck on ${at}`).not.toHaveAttribute("data-screen", at === "prologue" ? "none" : at, { timeout: 90_000 });
  }
  throw new Error(`no end after ${seen.join(", ")}`);
}

test("the whole campaign, from a new player to its end: every chapter, the story chapters, the side quest, and no dead end", async ({ page }) => {
  test.setTimeout(600_000);
  await newcomer(page);
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-map-unlock-5")).toContainText("The Fourth Proving");
  await expect(page.getByTestId("ws-map-unlock-6")).toContainText("when you have read Chapter 5");
  await expect(page.getByTestId("ws-map-story-5")).toHaveCount(0);
  await page.getByTestId("ws-map-close").click();

  // the Prologue, Chapters 1 to 4, and on into the story without a stop
  const met = await playOn(page, (s) => s === "story-ch5-0");
  expect(met.filter((s) => s.startsWith("puzzle-")).length).toBe(18);
  expect(met.filter((s) => s.startsWith("end-"))).toEqual(["end-1", "end-2", "end-3", "end-4"]);
  await expect(page.getByTestId("ws-position")).toContainText("Chapter 5: The Shivering Saddle");
  await expect(page.getByTestId("ws-story-note")).toContainText("nothing to solve");
  await expect(page.getByTestId("ws-backdrop")).toHaveAttribute("data-scene", "aerie-dusk");
  await axe(page);

  // a reload picks the story up where it was left; the map shows it, and the landing page says so
  await page.getByTestId("ws-story-next").click();
  await expect(page.locator("#ws-story-h")).toHaveText("The Fifth Proving");
  await expect(page.locator("#ws-story-h")).toBeFocused();
  await page.reload();
  await expect(page.locator("#ws-story-h")).toHaveText("The Fifth Proving", { timeout: 60_000 });
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-map-ch5")).toHaveAttribute("aria-current", "step");
  await expect(page.getByTestId("ws-map-close")).toHaveText("Back to the story");
  await axe(page);
  await page.getByTestId("ws-map-close").click();

  // on a phone, the Stormwall's scenes (no painting yet) and the end
  await page.setViewportSize({ width: 390, height: 844 });
  await playOn(page, (s) => s === "story-ch6-1");
  await expect(page.getByTestId("ws-intro-kicker")).toContainText("The Stormwall");
  await expect(page.getByTestId("ws-backdrop")).toHaveCount(0);
  await noOverflow(page);
  await playOn(page, (s) => s === "campaign-end");
  const end = page.getByTestId("ws-campaign-end");
  await expect(end).toContainText("The campaign is complete");
  await expect(end.getByTestId("ws-finale-chapters").locator("li")).toHaveCount(4);
  await expect(page.getByTestId("ws-position").locator(".ws-pos-short")).toHaveText("Complete");
  await noOverflow(page);
  await axe(page);
  const [study] = await Promise.all([page.waitForEvent("download"), end.getByTestId("ws-trade-study").click()]);
  expect(study.suggestedFilename()).toMatch(/\.md$/);

  // the side quest is still offered, and hands back to the campaign's end
  await end.getByTestId("ws-quest-go-sq-aeries").click();
  await playOn(page, (s) => s === "campaign-end");
  await expect(end.getByTestId("ws-finale-chapters").locator("li")).toHaveCount(5);
  await expect(end.getByTestId("ws-quest-go-sq-aeries")).toHaveCount(0);

  // the map reads a story chapter again, and comes back to the map
  await end.getByTestId("ws-finale-map").click();
  await expect(page.getByTestId("ws-map-close")).toHaveText("Back to the campaign's end");
  await page.getByTestId("ws-map-codex-ember-wyrm").click();
  await expect(page.getByTestId("ws-codex-breath")).toContainText("Middle Glow");
  await axe(page);
  await page.getByTestId("ws-codex-back").click();
  await page.getByTestId("ws-map-story-7").click();
  await expect(page.locator("#ws-story-h")).toHaveText("The Dusk Patrol");
  await page.getByTestId("ws-story-next").click();
  await page.getByTestId("ws-story-next").click();
  await expect(page.locator("#ws-story-h")).toHaveText("What We Told the Riders");
  await expect(page.getByTestId("ws-story-next")).toHaveText("Back to the map");
  await page.getByTestId("ws-story-next").click();
  await expect(page.getByTestId("ws-map")).toBeVisible();

  // restarting Chapter 4 closes the story again until its Proving is locked
  await page.getByTestId("ws-map-close").click();
  await page.getByTestId("ws-menu").click();
  await page.getByTestId("ws-restart-chapter").click();
  await page.getByTestId("ws-confirm-ch-yes").click();
  await expect(page.getByTestId("ws-position")).toContainText("Chapter 4", { timeout: 60_000 });
  await page.getByTestId("ws-position").click();
  await expect(page.getByTestId("ws-map-unlock-5")).toBeVisible();
});
