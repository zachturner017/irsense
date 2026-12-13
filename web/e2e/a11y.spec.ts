import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// Automated WCAG 2 A/AA checks (axe-core, bundled in node_modules; no network). Automated checks find only part of the problems.
for (const [name, url] of [["imager", "/?view=imager"], ["IRST", "/?view=irst"]] as const) {
  for (const scheme of ["light", "dark"] as const) {
    test(`axe: ${name} page, ${scheme} theme, has no WCAG A/AA violations`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.goto(url);
      await expect(page.locator(".control").first()).toBeVisible({ timeout: 30_000 });
      await expect(page.locator(name === "IRST" ? '[data-testid="irst-headline-pd90"]' : '[data-testid="explain-pd"]')).not.toBeEmpty({ timeout: 30_000 });
      await page.waitForTimeout(1500);
      const res = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      const summary = res.violations.map((v) => `${v.id} (${v.impact}): ${v.help} — ${v.nodes.length} nodes, e.g. ${v.nodes[0]?.target?.join(" ")}`);
      expect(summary, summary.join("\n")).toEqual([]);
    });
  }
}

test("axe: imager with the explanation drawer open and IRST in panoramic mode with the image panel", async ({ page }) => {
  await page.goto("/?view=imager");
  await expect(page.getByTestId("explain-pd")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("explain-pd").click();
  await page.waitForTimeout(800);
  let res = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(res.violations.map((v) => `${v.id}: ${v.nodes[0]?.target?.join(" ")}`)).toEqual([]);

  await page.goto("/?view=irst");
  await expect(page.getByTestId("irst-headline-pd90")).not.toBeEmpty({ timeout: 30_000 });
  await page.locator(".control[data-key='scan.mode'] select").selectOption("panoramic");
  await expect(page.getByTestId("irst-image-stats")).toContainText("Source peak statistic", { timeout: 60_000 });
  await page.waitForTimeout(800);
  res = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(res.violations.map((v) => `${v.id}: ${v.nodes[0]?.target?.join(" ")}`)).toEqual([]);
});

for (const scheme of ["light", "dark"] as const) {
  test(`axe: landing page, ${scheme} theme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    await expect(page.getByTestId("landing")).toBeVisible();
    const res = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    expect(res.violations.map((v) => `${v.id}: ${v.nodes[0]?.target?.join(" ")}`)).toEqual([]);
  });
}
