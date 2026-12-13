import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// Every test: block and record any request that is not to the local server, and fail on page errors.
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
    if (m.type() === "error") errors.push(m.text());
  });
});

test.afterEach(() => {
  expect(external, "requests to non-local hosts").toEqual([]);
  expect(errors, "page errors").toEqual([]);
});

type Render = { id: number; fidelity: string; t: number; recv_ms: number; work_ms: number };

async function ready(page: Page, url = "/?view=imager") {
  await page.goto(url);
  await expect(page.getByTestId("status")).toHaveAttribute("data-fidelity", "full", { timeout: 30_000 });
}

const renders = (page: Page) => page.evaluate(() => window.__irsense.renders as Render[]);
const nRenders = async (page: Page) => (await renders(page)).length;

/** Wait for the full-fidelity render of the newest request after ``n`` renders. */
async function waitFull(page: Page, n: number) {
  await page.waitForFunction(
    (n) => {
      const r = window.__irsense.renders;
      const latest = window.__irsense.stream!.latestId;
      return r.length > n && r.slice(n).some((x) => x.id === latest && x.fidelity === "full");
    },
    n,
    { timeout: 30_000 },
  );
}

const slider = (page: Page, key: string) => page.locator(`.control[data-key="${key}"] input[type=range]`);
const numBox = (page: Page, key: string) => page.locator(`.control[data-key="${key}"] input.num`);

test("loads offline: all seven plots, no external requests", async ({ page }) => {
  await ready(page);
  for (const id of ["pd", "budget", "spectra", "diurnal", "mtf", "noise", "image"]) await expect(page.locator(`#panel-${id}`)).toBeVisible();
  await expect(page.locator("#panel-pd canvas")).toHaveCount(2);
  await expect(page.locator("canvas.image")).toBeVisible();
  // photon imager only: no detector-kind or bolometer controls
  await expect(page.locator('.control[data-key="detector.kind"]')).toHaveCount(0);
  await expect(page.locator('.control[data-key="detector.netd_mk_f1"]')).toHaveCount(0);
  await expect(page.locator('.control[data-key="detector.read_noise_e"]')).toHaveCount(1);
  // the page asked for nothing but itself
  const hosts = await page.evaluate(() => [...new Set(performance.getEntriesByType("resource").map((e) => new URL(e.name).host))]);
  expect(hosts.every((h) => h.startsWith("127.0.0.1"))).toBe(true);
});

test("controls follow the schema: conditional controls, invalid typed values", async ({ page }) => {
  await ready(page);
  await expect(page.locator('.control[data-key="platform.depression_deg"]')).toHaveCount(0);
  await page.locator('.control[data-key="platform.mode"] select').selectOption("fixed_depression");
  await expect(page.locator('.control[data-key="platform.depression_deg"]')).toHaveCount(1);
  const box = numBox(page, "optics.aperture_diameter_m");
  await box.fill("-1");
  await expect(box).toHaveAttribute("aria-invalid", "true");
  await box.fill("0.12");
  await expect(box).toHaveAttribute("aria-invalid", "false");
  const n = await nRenders(page);
  await waitFull(page, n - 1);
  expect(page.url()).toContain("#c=");
});

test("latency: edit to plots on screen, preview and full", async ({ page }) => {
  test.setTimeout(240_000);
  await ready(page);
  await page.evaluate(() => {
    (window as unknown as { __inputs: number[] }).__inputs = [];
    document.addEventListener("input", () => (window as unknown as { __inputs: number[] }).__inputs.push(performance.now()), true);
  });
  const edits: [string, string][] = [
    ["sensor", "optics.aperture_diameter_m"],
    ["detection", "processing.pfa_per_pixel"],
    ["weather", "atmosphere.rh_pct"],
    ["geometry", "platform.altitude_agl_m"],
    ["time of day", "site.local_hour"],
    ["target size", "scene.target.length_m"],
    ["target material", "scene.target.material"],
  ];
  const rows: Record<string, unknown>[] = [];
  for (const [cls, key] of edits) {
    const s = page.locator(`.control[data-key="${key}"] input[type=range], .control[data-key="${key}"] select`).first();
    await s.scrollIntoViewIfNeeded();
    const prev: number[] = [], full: number[] = [], work: number[] = [];
    for (let i = 0; i < 6; i++) {
      const n = await nRenders(page);
      await s.focus();
      await page.keyboard.press(i % 2 ? "ArrowUp" : "ArrowDown"); // steps a slider or a closed select
      await waitFull(page, n);
      const r = (await renders(page)).slice(n);
      const tin = await page.evaluate(() => (window as unknown as { __inputs: number[] }).__inputs.at(-1)!);
      const latest = await page.evaluate(() => window.__irsense.stream!.latestId);
      const p = r.find((x) => x.id === latest && x.fidelity === "preview");
      const f = r.find((x) => x.id === latest && x.fidelity === "full")!;
      if (p) prev.push(p.t - tin);
      full.push(f.t - tin);
      work.push(...r.map((x) => x.work_ms));
    }
    const med = (a: number[]) => (a.length ? [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)] : NaN);
    rows.push({ class: cls, key, preview_ms_median: +med(prev).toFixed(1), full_ms_median: +med(full).toFixed(1), full_ms_max: +Math.max(...full).toFixed(1), chart_update_ms_max: +Math.max(...work).toFixed(1) });
  }
  // a drag: 40 slider steps at ~60 Hz, then measure how long until the final full result is on screen
  const s = slider(page, "atmosphere.rh_pct");
  await s.focus();
  const n0 = await nRenders(page);
  const t0 = Date.now();
  for (let i = 0; i < 40; i++) {
    await page.keyboard.press("ArrowRight");
    await page.waitForTimeout(16);
  }
  const dragMs = Date.now() - t0;
  const tEnd = await page.evaluate(() => (window as unknown as { __inputs: number[] }).__inputs.at(-1)!);
  await waitFull(page, n0);
  const r = (await renders(page)).slice(n0);
  const latest = await page.evaluate(() => window.__irsense.stream!.latestId);
  const settle = r.find((x) => x.id === latest && x.fidelity === "full")!.t - tEnd;
  const drag = {
    steps: 40,
    drag_ms: dragMs,
    previews_shown_during_drag: r.filter((x) => x.fidelity === "preview" && x.t <= tEnd).length,
    full_on_screen_after_release_ms: +settle.toFixed(1),
    chart_update_ms_max: +Math.max(...r.map((x) => x.work_ms)).toFixed(1),
  };
  const out = { measured: new Date().toISOString(), edits: rows, drag };
  console.log(JSON.stringify(out, null, 1));
  const here = dirname(fileURLToPath(import.meta.url));
  mkdirSync(join(here, "..", "..", "out"), { recursive: true });
  writeFileSync(join(here, "..", "..", "out", "e2e_latency.json"), JSON.stringify(out, null, 1));
  for (const row of rows) expect(row.full_ms_median as number).toBeLessThan(2000);
});

test("URL holds the config diff and round-trips", async ({ page, browser }) => {
  await ready(page);
  const n = await nRenders(page);
  await numBox(page, "atmosphere.rh_pct").fill("80");
  await waitFull(page, n);
  await page.locator('.control[data-key="site.local_hour"] input.num').fill("5.5");
  await page.getByLabel("Noise seed").fill("7");
  await waitFull(page, n + 1);
  const url = page.url();
  const pd90 = await page.getByTestId("headline-pd90").textContent();
  const hash = new URLSearchParams(new URL(url).hash.slice(1));
  const diff = JSON.parse(Buffer.from(hash.get("c")!, "base64url").toString());
  expect(diff).toEqual({ atmosphere: { rh_pct: 80 }, site: { local_hour: 5.5 } });
  expect(hash.get("s")).toBe("7");
  const p2 = await browser.newPage();
  await p2.context().route("**/*", (route) => (new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort()));
  await ready(p2, url);
  await expect(p2.locator('.control[data-key="atmosphere.rh_pct"] input.num')).toHaveValue("80");
  await expect(p2.getByLabel("Noise seed")).toHaveValue("7");
  await expect(p2.getByTestId("headline-pd90")).toHaveText(pd90!);
  await p2.close();
});

test("pin a reference and overlay it", async ({ page }) => {
  await ready(page);
  await page.getByRole("button", { name: "Pin reference" }).click();
  await expect(page.getByText(/Dashed lines: pinned reference/)).toBeVisible();
  const n = await nRenders(page);
  await numBox(page, "optics.aperture_diameter_m").fill("0.05");
  await waitFull(page, n);
  await expect(page.locator("#panel-pd .u-legend")).toContainText(["Pd (pinned)"]);
  await expect(page.locator("#panel-noise .u-legend")).toContainText("total σ (pinned)");
  await page.getByRole("button", { name: "Unpin reference" }).click();
  await expect(page.locator("#panel-pd .u-legend").first()).not.toContainText("pinned");
});

test("band switch: LWIR and SWIR apply their detector presets, SWIR carries its approximation notices", async ({ page }) => {
  await ready(page);
  const swir = page.getByRole("button", { name: "SWIR", exact: true });
  await expect(swir).toBeEnabled();
  const n = await nRenders(page);
  await page.getByRole("button", { name: "LWIR" }).click();
  await waitFull(page, n);
  await expect(page.getByRole("button", { name: "LWIR" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("band")).toHaveText("8–12 µm");
  await expect(numBox(page, "detector.read_noise_e")).toHaveValue("300");
  const n2 = await nRenders(page);
  await swir.click();
  await waitFull(page, n2);
  await expect(swir).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("band")).toHaveText("0.92–1.7 µm");
  await expect(numBox(page, "detector.read_noise_e")).toHaveValue("50");
  await expect(numBox(page, "detector.temperature_k")).toHaveValue("290");
  // the SWIR notices name the approximations rather than hiding them
  await expect(page.getByTestId("validity")).toContainText(/validity notice/);
  await expect(page.getByRole("button", { name: "eSWIR" })).toBeEnabled();
});

test("dragging a band edge on the spectra plot edits the band", async ({ page }) => {
  await ready(page);
  const chart = page.locator("#panel-spectra .chart").first();
  await chart.scrollIntoViewIfNeeded();
  const over = chart.locator(".u-over");
  const box = (await over.boundingBox())!;
  // find the pixel of the 3.4 µm edge from uPlot itself
  const x = await chart.evaluate((el) => (el as unknown as { __uplot: { valToPos(v: number, s: string): number } }).__uplot.valToPos(3.4, "x"));
  const n = await nRenders(page);
  await page.mouse.move(box.x + x, box.y + box.height / 2);
  await page.mouse.down();
  for (let i = 1; i <= 10; i++) await page.mouse.move(box.x + x + i * 3, box.y + box.height / 2);
  await page.mouse.up();
  await waitFull(page, n);
  const v = Number(await numBox(page, "band.lambda_min_um").inputValue());
  expect(v).toBeGreaterThan(3.42);
  await expect(page.getByTestId("band")).toContainText(String(v));
});

test("clicking the Pd plot picks the detail range", async ({ page }) => {
  await ready(page);
  const over = page.locator("#panel-pd .u-over").first();
  const box = (await over.boundingBox())!;
  const n = await nRenders(page);
  await page.mouse.click(box.x + box.width * 0.8, box.y + box.height / 2);
  await waitFull(page, n);
  const r = Number(await page.getByLabel("Detail range (km)").inputValue());
  expect(r).toBeGreaterThan(10.3);
  await expect(page.locator("#h-budget")).toContainText(`${+r.toPrecision(3)} km`);
  expect(page.url()).toContain("r=");
});

test("exports: results CSV, YAML save and load, panel PNG and CSV", async ({ page }, info) => {
  await ready(page);
  await page.getByText("Export").click();
  let dl = page.waitForEvent("download");
  await page.getByRole("button", { name: /Results CSV/ }).click();
  let f = await (await dl).path();
  expect(readFileSync(f, "utf8")).toMatch(/^# irsense .* config_hash/);

  await numBox(page, "atmosphere.visibility_km").fill("12");
  await page.getByText("Export").click();
  dl = page.waitForEvent("download");
  await page.getByRole("button", { name: /Save config/ }).click();
  f = await (await dl).path();
  const yaml = readFileSync(f, "utf8");
  expect(yaml).toContain("visibility_km: 12");

  // load it back after changing the value
  await numBox(page, "atmosphere.visibility_km").fill("30");
  const p = info.outputPath("cfg.yaml");
  writeFileSync(p, yaml);
  await page.getByTestId("yaml-input").setInputFiles(p);
  await expect(numBox(page, "atmosphere.visibility_km")).toHaveValue("12");

  dl = page.waitForEvent("download");
  await page.locator("#panel-mtf").getByRole("button", { name: "PNG" }).click();
  f = await (await dl).path();
  const png = readFileSync(f);
  expect(png.subarray(1, 4).toString()).toBe("PNG");
  expect(png.length).toBeGreaterThan(5000);

  dl = page.waitForEvent("download");
  await page.locator("#panel-budget").getByRole("button", { name: "PNG" }).click();
  expect(readFileSync(await (await dl).path()).subarray(1, 4).toString()).toBe("PNG");

  dl = page.waitForEvent("download");
  await page.locator("#panel-noise").getByRole("button", { name: "CSV" }).click();
  expect(readFileSync(await (await dl).path(), "utf8").split("\n")[0]).toContain("sigma_total_e");
});

test("presets: photon presets only, labelled illustrative", async ({ page }) => {
  await ready(page);
  const opts = await page.getByLabel("Preset").locator("option").allTextContents();
  expect(opts.some((o) => /microbolometer/i.test(o))).toBe(false);
  expect(opts.filter((o) => o.includes("(illustrative)")).length).toBeGreaterThan(0);
  const n = await nRenders(page);
  const choice = opts.find((o) => /dusk/i.test(o))!;
  await page.getByLabel("Preset").selectOption({ label: choice });
  await waitFull(page, n);
  expect(page.url()).toContain("#c=");
});

test("every plot has an explainer drawer with equations, inputs and confidence tags", async ({ page }) => {
  await ready(page);
  for (const id of ["pd", "budget", "spectra", "diurnal", "mtf", "noise", "image"]) {
    await expect(page.getByTestId(`confidence-${id}`).locator(".conf-chip").first()).toBeVisible();
    await page.getByTestId(`explain-${id}`).click();
    const d = page.getByTestId("drawer");
    await expect(d.locator(".katex-display").first()).toBeVisible();
    await expect(d.locator(".katex-error")).toHaveCount(0);
    await expect(d.locator(".keys li").first()).toBeVisible();
  }
  // the transmittance tag carries the held-out LBLRTM comparison numbers from the server, not typed in the page
  await expect(page.getByTestId("confidence-pd")).toContainText("compared with LBLRTM");
  // an input link jumps to its control in the rail
  await page.getByTestId("explain-mtf").click();
  await page.getByTestId("drawer").getByRole("button", { name: "Jitter" }).click();
  await expect(page.locator('.control[data-key="optics.jitter_urad_rms"]')).toHaveClass(/flash/);
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("drawer")).toHaveCount(0);
});

test("validity: amber badge outside the validated envelope, red blocks out-of-limit input", async ({ page }) => {
  await ready(page);
  await expect(page.getByTestId("validity")).toContainText("In validated range");
  const n = await nRenders(page);
  const box = numBox(page, "optics.wfe_rms_waves_at_band_center");
  await box.fill("0.25");
  await box.press("Enter");
  await waitFull(page, n);
  await expect(page.getByTestId("validity")).toContainText("1 validity notice");
  await expect(page.locator('.control[data-key="optics.wfe_rms_waves_at_band_center"] [data-testid=amber-badge]')).toContainText("outside validated range");
  await expect(page.locator('.control[data-key="optics.wfe_rms_waves_at_band_center"] [data-testid=amber-badge]')).toBeVisible();
  await page.getByTestId("validity").click();
  await expect(page.getByTestId("drawer")).toContainText("mtf_wfe");
  // a value past the schema limit is refused in the control (red) and never sent
  const m = await nRenders(page);
  await box.fill("5");
  await expect(box).toHaveAttribute("aria-invalid", "true");
  await page.waitForTimeout(600);
  expect(await nRenders(page)).toBe(m);
});

test("what changed: an aperture edit is split between collection and blur", async ({ page }) => {
  await ready(page);
  const n = await nRenders(page);
  const box = numBox(page, "optics.aperture_diameter_m");
  await box.fill("0.15");
  await box.press("Enter");
  await waitFull(page, n);
  const chip = page.getByTestId("what-changed");
  await expect(chip).toContainText("Aperture diameter", { timeout: 15_000 });
  await chip.locator("button.summary").click();
  const table = page.getByTestId("stage-table");
  await expect(table).toContainText("Collection, detector and noise");
  await expect(table).toContainText("Blur and sampling");
  await expect(table).not.toContainText("Atmospheric transmission");
});

test("uncertainty toggle shades the Pd envelope and shows the headline spread", async ({ page }) => {
  await ready(page, "/#c=" + Buffer.from(JSON.stringify({ platform: { ranges: { stop_km: 120 } } })).toString("base64url"));
  await page.getByTestId("uncertainty").click();
  await expect(page.getByTestId("spread").first()).toContainText("ensemble", { timeout: 30_000 });
  await expect(page.getByTestId("ensemble-note")).toContainText("12 members");
  const ens = await page.evaluate(() => {
    const s = window.__irsense.state!();
    return s.payload?.result.headline.range_pd90;
  });
  expect(ens?.status).toBe("within");
  // an edit drops the old envelope until the new one arrives
  const n = await nRenders(page);
  const box = numBox(page, "atmosphere.visibility_km");
  await box.fill("10");
  await box.press("Enter");
  await waitFull(page, n);
  await expect(page.getByTestId("spread").first()).toContainText("ensemble", { timeout: 30_000 });
});

test("guided scenario: steps apply, the first is pinned, ranges are recorded, the claim is revealed", async ({ page }) => {
  await ready(page);
  await page.getByTestId("guided-menu").selectOption("fog");
  await expect(page.getByTestId("guided-seen-0")).toContainText("km", { timeout: 30_000 });
  await expect(page.locator(".pin-label")).toContainText("A shallow fog layer: clear");
  await page.getByTestId("guided-step-1").click();
  await expect(page.getByTestId("guided-seen-1")).toContainText("km", { timeout: 30_000 });
  const v = await page.evaluate(() => window.__irsense.state!().cfg);
  expect((v.atmosphere as Record<string, number>).fog_visibility_km).toBe(0.3);
  const [a, b] = await Promise.all([0, 1].map((i) => page.getByTestId(`guided-seen-${i}`).innerText()));
  expect(parseFloat(b)).toBeLessThan(0.5 * parseFloat(a));
  await page.getByTestId("guided-reveal").click();
  await expect(page.getByTestId("guided-claim")).toContainText("more than half");
});

test("sensitivity sparklines appear beside controls after a pause and follow the physics", async ({ page }) => {
  test.setTimeout(240_000);
  await ready(page);
  const aperture = page.locator('.control[data-key="optics.aperture_diameter_m"] [data-testid=spark]');
  await expect(aperture).toBeVisible({ timeout: 120_000 });
  // bigger aperture, longer range: the curve ends higher than it starts
  const label = (await aperture.getAttribute("title")) ?? "";
  const [a, b] = [...label.matchAll(/([\d.]+) km at/g)].map((m) => parseFloat(m[1]));
  expect(b).toBeGreaterThan(a);
  await expect(page.locator('.control[data-key="atmosphere.visibility_km"] [data-testid=spark]')).toBeVisible({ timeout: 120_000 });
  // an edit dims the old curves (they are recomputed after the next pause)
  const n = await nRenders(page);
  const box = numBox(page, "optics.aperture_diameter_m");
  await box.fill("0.15");
  await box.press("Enter");
  await waitFull(page, n);
  await expect(aperture).toHaveClass(/stale/);
  // switched off: no sparklines
  await page.getByTestId("sens-toggle").uncheck();
  await expect(page.getByTestId("spark")).toHaveCount(0);
});

// ---------------------------------------------------------------------------------- A/B comparison
test("A/B compare: B starts equal to A, editing B changes only B, legends name the other side, the link restores both", async ({ page }) => {
  await ready(page);
  await page.getByTestId("ab-toggle").click();
  await expect(page.getByTestId("ab-summary")).toBeVisible();
  // identical at first
  await expect(page.getByTestId("ab-diff")).toContainText("identical", { timeout: 30_000 });
  await expect.poll(async () => page.getByTestId("ab-d-range_pd90").innerText(), { timeout: 30_000 }).not.toBe("…");
  const a0 = await page.getByTestId("ab-a-range_pd90").innerText();
  // edit B (default selection after enabling): halve the aperture, which must shorten B's range only
  await numBox(page, "optics.aperture_diameter_m").fill("0.01");
  await expect(page.getByTestId("ab-diff")).toContainText("differs from A", { timeout: 30_000 });
  await expect.poll(async () => page.getByTestId("ab-b-range_pd90").innerText(), { timeout: 30_000 }).not.toBe(a0);
  expect(await page.getByTestId("ab-a-range_pd90").innerText()).toBe(a0);
  // the plot being edited is B; its legend names A as the dashed overlay
  await expect(page.locator("#panel-pd .u-legend").first()).toContainText("Pd (A)");
  // switching to edit A shows A's value in the box and B as the overlay
  await page.getByTestId("edit-A").click();
  await expect(numBox(page, "optics.aperture_diameter_m")).not.toHaveValue("0.05");
  await expect(page.locator("#panel-pd .u-legend").first()).toContainText("Pd (B)");
  // the share link carries both configurations
  const url = page.url();
  expect(url).toContain("b=");
  const p2 = await page.context().newPage();
  await ready(p2, url);
  await expect(p2.getByTestId("ab-summary")).toBeVisible();
  await expect(p2.getByTestId("ab-diff")).toContainText("differs from A", { timeout: 30_000 });
  await p2.close();
  // turning it off closes the second stream and removes B from the link
  await page.getByTestId("ab-toggle").click();
  await expect(page.getByTestId("ab-summary")).toHaveCount(0);
  expect(page.url()).not.toContain("b=");
});

test("A/B compare: pin is disabled while comparing and the old pin overlay still works without it", async ({ page }) => {
  await ready(page);
  await page.getByTestId("ab-toggle").click();
  await expect(page.getByRole("button", { name: "Pin reference" })).toBeDisabled();
  await page.getByTestId("ab-toggle").click();
  await expect(page.getByRole("button", { name: "Pin reference" })).toBeEnabled();
});

test("structured clutter: control exists, is off by default, and becomes the dominant noise term when large", async ({ page }) => {
  await ready(page);
  const box = numBox(page, "scene.clutter_rms_fraction");
  await expect(box).toHaveValue("0");
  await expect(page.getByTestId("dominant")).not.toContainText("structured clutter");
  const n = await nRenders(page);
  await box.fill("0.5");
  await waitFull(page, n);
  await expect(page.getByTestId("dominant")).toContainText("structured clutter");
  await expect(page.getByText("clutter.py (parametric clutter)").first()).toBeVisible();
});

test("geometry panel shows the target in the field of view and follows the aspect angle", async ({ page }) => {
  await ready(page);
  const px = page.getByTestId("geo-pixels");
  await expect(px).toContainText("target");
  const before = await px.textContent();
  const n = await nRenders(page);
  await numBox(page, "scene.target.aspect_deg").fill("90");
  await waitFull(page, n);
  await expect.poll(async () => await px.textContent()).not.toBe(before);
});

test("hot spot shows up as a target face in the spectra plot when seen from behind", async ({ page }) => {
  await ready(page);
  await numBox(page, "scene.target.hotspot_area_m2").fill("0.3");
  let n = await nRenders(page);
  await numBox(page, "scene.target.aspect_deg").fill("170");
  await waitFull(page, n);
  await expect(page.locator("#panel-geometry")).toContainText("hot spot");
  await expect(page.locator("#panel-spectra")).toContainText("hot spot");
});

test("an airborne target shows what is behind it in the geometry panel", async ({ page }) => {
  await ready(page);
  let n = await nRenders(page);
  await numBox(page, "scene.target.altitude_agl_m").fill("1000");
  await waitFull(page, n);
  await expect(page.locator("#panel-geometry")).toContainText("behind target: ground");
  n = await nRenders(page);
  await numBox(page, "platform.altitude_agl_m").fill("400");
  await waitFull(page, n);
  await expect.poll(async () => await page.locator("#panel-geometry").textContent()).toContain("behind target: sky");
});

test("IRST page: separate controls and results, imager page unchanged", async ({ page }) => {
  await ready(page);
  const imagerKeys = await page.locator("[data-key]").count();
  await page.getByTestId("page-irst").click();
  await expect(page).toHaveURL(/view=irst/);
  await expect(page.getByTestId("irst-headline-pd90")).not.toBeEmpty({ timeout: 30_000 });
  await expect(page.locator("#panel-irst-pd")).toBeVisible();
  await expect(page.locator("#panel-irst-budget")).toBeVisible();
  await expect(page.locator("#panel-irst-far")).toBeVisible();
  await expect(page.locator("#panel-irst-spectrum")).toBeVisible();
  // IRST-only controls are present; imager-only ones (thermal target, platform depression) are not
  expect(await page.locator("[data-key='source.temperature_k']").count()).toBeGreaterThan(0);
  expect(await page.locator("[data-key='platform.depression_deg']").count()).toBe(0);
  const before = await page.getByTestId("irst-headline-pd90").textContent();
  await numBox(page, "source.area_m2").fill("0.02");
  await expect.poll(async () => await page.getByTestId("irst-headline-pd90").textContent(), { timeout: 30_000 }).not.toBe(before);
  // back to the imager: its state is untouched
  await page.getByTestId("page-imager").click();
  await ready(page);
  expect(await page.locator("[data-key]").count()).toBe(imagerKeys);
});

test("IRST page: false-alarm rate moves the detection range", async ({ page }) => {
  await page.goto("/?view=irst");
  await expect(page.getByTestId("irst-headline-pd90")).not.toBeEmpty({ timeout: 30_000 });
  const a = await page.getByTestId("irst-headline-pd90").textContent();
  await numBox(page, "detection.false_alarms_per_hour").fill("0.001");
  await expect.poll(async () => await page.getByTestId("irst-headline-pd90").textContent(), { timeout: 30_000 }).not.toBe(a);
});

test("IRST page: scan mode shows tiles and revisit, and the band comparison runs", async ({ page }) => {
  await page.goto("/?view=irst");
  await expect(page.getByTestId("irst-headline-pd90")).not.toBeEmpty({ timeout: 30_000 });
  await expect(page.locator(".control[data-key='scan.scan_rate_deg_s']")).toHaveCount(0);          // panoramic-only control is hidden
  const sel = page.locator(".control[data-key='scan.mode'] select");
  await sel.selectOption("panoramic");
  await expect(page.locator(".control[data-key='scan.scan_rate_deg_s']")).toHaveCount(1);
  await expect(page.getByTestId("irst-revisit")).toContainText(/s$/, { timeout: 30_000 });
  const revisit = await page.getByTestId("irst-revisit").textContent();
  await numBox(page, "scan.scan_rate_deg_s").fill("10");
  await expect.poll(async () => await page.getByTestId("irst-revisit").textContent(), { timeout: 30_000 }).not.toBe(revisit);
  await expect(page.getByTestId("irst-sun")).toContainText("Sun");
  await page.getByTestId("irst-shootout-run").click();
  await expect(page.getByTestId("irst-shootout-table")).toContainText("MWIR", { timeout: 90_000 });
  await expect(page.getByTestId("irst-shootout-table")).toContainText("LWIR");
});

test("IRST page: fluctuation and cloud controls appear only when chosen", async ({ page }) => {
  await page.goto("/?view=irst");
  await expect(page.getByTestId("irst-headline-pd90")).not.toBeEmpty({ timeout: 30_000 });
  await expect(page.locator(".control[data-key='source.fluct_sigma']")).toHaveCount(0);
  await page.locator(".control[data-key='source.fluctuation'] select").selectOption("lognormal");
  await expect(page.locator(".control[data-key='source.fluct_sigma']")).toHaveCount(1);
  await expect(page.locator(".control[data-key='background.cloud_height_m']")).toHaveCount(0);
  await page.locator(".control[data-key='background.kind'] select").selectOption("cloud");
  await expect(page.locator(".control[data-key='background.cloud_height_m']")).toHaveCount(1);
  await expect(page.getByTestId("irst-headline-pd90")).not.toBeEmpty();
});

test("IRST page: synthetic image panel shows two frames and amber notices", async ({ page }) => {
  await page.goto("/?view=irst");
  await expect(page.getByTestId("irst-image-stats")).toContainText("Source peak statistic", { timeout: 60_000 });
  await expect(page.getByTestId("irst-frame")).toBeVisible();
  await expect(page.getByTestId("irst-zimage")).toBeVisible();
  await expect(page.getByTestId("irst-image-notices")).toContainText("synthetic");
  const before = await page.getByTestId("irst-image-stats").textContent();
  await page.getByTestId("irst-image-new").click();
  await expect(page.getByTestId("irst-image-stats")).not.toHaveText(before ?? "", { timeout: 30_000 });
});
