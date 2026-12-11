import { defineConfig } from "@playwright/test";

// The suite runs against the real server (python -m irsense serve) serving the built frontend in
// web/dist.  Every test blocks all non-local network traffic and fails if anything tries it.
const PORT = Number(process.env.IRSENSE_E2E_PORT ?? 8766);

export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}/`,
    viewport: { width: 1600, height: 1000 },
    trace: "off",
    launchOptions: {
      // belt and braces: DNS for anything but localhost fails at the browser level too
      args: ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost"],
      ...(process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {}),
    },
  },
  webServer: {
    command: `${process.env.PYTHON ?? "python"} -m irsense serve --host 127.0.0.1 --port ${PORT}`,
    cwd: "..",
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
