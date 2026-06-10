// playwright.config.ts
//
// UI-layer config. Points at the hosted Knowledge Assistant by default; override
// with KA_BASE_URL (e.g. to run against a local build or the reference mock's
// page). The UI suite deliberately stays SMALL: it verifies only what is genuinely
// UI-specific - that answers/citations render and that the documents panel scopes
// to the selected region/role. Access/lifecycle/citation-correctness logic is
// proven far more cheaply at the API layer and is NOT re-tested here.

import { defineConfig, devices } from '@playwright/test';

const BASE_URL =
  process.env.KA_BASE_URL || 'https://main-knowledge-assistant.newpage.workers.dev';

export default defineConfig({
  testDir: './tests/ui',
  // Retry once everywhere (not just CI). The suite is mostly deterministic, but
  // the full-matrix panel walk switches context many times against a live host;
  // a single retry absorbs any residual render-timing blip without masking a
  // real, repeatable failure (a genuine defect fails both attempts).
  retries: 1,
  workers: process.env.CI ? 2 : undefined,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
  timeout: 30_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL: BASE_URL,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: process.env.CI ? 'retain-on-failure' : 'off',
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    // Cross-browser is cheap insurance for a rendering-focused suite.
    { name: 'firefox', use: { ...devices['Desktop Firefox'] } },
  ],
});
