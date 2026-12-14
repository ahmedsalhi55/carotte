import { defineConfig, devices } from "@playwright/test";

// Smoke tests for the app shell. The API is mocked in each test (tests/fixtures.ts), so no
// backend or data is needed. Locally an already running `npm run dev` is reused.
// PW_CHROMIUM_PATH lets a machine use an already downloaded Chromium instead of installing one.
export default defineConfig({
  testDir: "tests",
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:3000",
    ...devices["Desktop Chrome"],
    viewport: { width: 1440, height: 900 },
    launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
  },
  webServer: {
    command: "npm run dev -- --port 3000",
    url: "http://localhost:3000",
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
