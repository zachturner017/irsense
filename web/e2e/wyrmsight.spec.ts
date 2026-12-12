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

async function fresh(page: Page) {
  await page.goto("/?view=wyrmsight");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await expect(page.getByTestId("ws-brief")).toContainText("305 K");
}

const AXE = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

test("puzzle 1.1: predict, miss, revise, pass, lock, resume after reload", async ({ page }) => {
  await fresh(page);
  await expect(page.getByTestId("ws-position")).toContainText("Can Heat Be Seen?");
  await page.getByTestId("ws-to-predict").click();
  await expect(page.getByTestId("ws-commit")).toBeDisabled();
  await page.getByLabel("Far Glow 8–12 µm").check();
  await page.getByTestId("ws-commit").click();
  await expect(page.getByLabel("Far Glow 8–12 µm")).toBeDisabled();          // the prediction is frozen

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
  await expect(page.getByTestId("ws-stars")).toContainText("★★☆");            // right prediction, one hint
  await expect(page.locator(".ws-physics .katex").first()).toBeVisible();

  const res = await new AxeBuilder({ page }).withTags(AXE).analyze();
  expect(res.violations.map((v) => `${v.id}: ${v.nodes[0]?.target?.join(" ")}`)).toEqual([]);

  await expect(page.getByTestId("ws-lock")).toBeDisabled();
  await page.getByTestId("ws-rationale").fill("A warm drake glows mostly in the Far Glow.");
  await page.getByTestId("ws-lock").click();
  await expect(page.getByTestId("ws-ledger")).toContainText("Can Heat Be Seen?");
  await expect(page.getByTestId("ws-not-yet")).toContainText("Brightest Is Not Best");

  await page.reload();                                                        // autosave: resumes at the next puzzle
  await expect(page.getByTestId("ws-not-yet")).toContainText("Brightest Is Not Best");
  await expect(page.getByTestId("ws-ledger")).toContainText("A warm drake glows mostly in the Far Glow.");
  await page.getByTestId("ws-restart").click();
  await expect(page.getByTestId("ws-brief")).toContainText("305 K");
});

for (const scheme of ["light", "dark"] as const) {
  test(`axe: Wyrmsight brief and slate, ${scheme} theme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await fresh(page);
    await page.getByTestId("ws-to-predict").click();
    await page.getByLabel("Middle Glow 3–5 µm").check();
    await page.getByTestId("ws-commit").click();
    await page.getByTestId("ws-hint").click();
    const res = await new AxeBuilder({ page }).withTags(AXE).analyze();
    expect(res.violations.map((v) => `${v.id}: ${v.nodes[0]?.target?.join(" ")}`)).toEqual([]);
  });
}
