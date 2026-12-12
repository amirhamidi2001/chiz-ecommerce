/**
 * Playwright end-to-end configuration.
 *
 * WHAT THIS SUITE IS
 * A real browser driving the real, running application against a real backend.
 * Every Vitest test in src/__tests__ renders components in jsdom with mocked
 * API calls; nothing there can prove that routing, the session cart, login and
 * the Django API actually work together. These tests do.
 *
 * !! THE BACKEND MUST BE RUNNING BEFORE YOU START THIS SUITE !!
 * `webServer` below starts ONE process: the Vite dev server for this frontend.
 * Playwright cannot manage the multi-service backend (Postgres, Redis, Django),
 * so you start that yourself, then seed it:
 *
 *   # 1. from the repository root: Postgres + Redis + Django (+ celery) + Vite
 *   docker compose -f docker-compose.dev.yml up --build
 *
 *   # 2. once the backend is up, seed the demo catalogue + the E2E customer
 *   docker compose -f docker-compose.dev.yml exec backend python manage.py seed_e2e
 *   #   (without Docker, from backend/:   python manage.py seed_e2e )
 *
 *   # 3. from frontend/
 *   npm run test:e2e
 *
 * (If the compose stack is already serving the frontend on :5173, Playwright
 * reuses it. Note the compose file publishes the frontend on :3000, not :5173;
 * either start the Vite server through Playwright as below, or set
 * E2E_BASE_URL=http://localhost:3000.)
 *
 * `e2e/global-setup.ts` runs first and fails FAST, with an actionable message,
 * if the backend is unreachable or the E2E data has not been seeded, instead of
 * letting the browser test time out with no explanation.
 *
 * ENVIRONMENT VARIABLES (all optional)
 *   E2E_BASE_URL      frontend origin under test          (http://localhost:5173)
 *   E2E_API_URL       backend API root; also handed to the Vite dev server that
 *                     Playwright starts, so both always agree  (http://localhost:8000/api)
 *   E2E_USER_EMAIL / E2E_USER_PASSWORD
 *                     the seeded customer; must match what `seed_e2e` used
 *   PLAYWRIGHT_CHROMIUM_EXECUTABLE
 *                     path to a Chromium/Chrome binary to use instead of the one
 *                     `npx playwright install chromium` downloads. For locked-down
 *                     machines that cannot reach Playwright's download CDN. Leave
 *                     unset normally: Playwright's own pinned build is what CI uses.
 *
 * ONE BROWSER ON PURPOSE: Chromium only for this first pass. Adding Firefox/WebKit
 * later is a matter of adding entries to `projects` and installing those browsers.
 */
import { defineConfig, devices } from '@playwright/test';

const BASE_URL = process.env.E2E_BASE_URL ?? 'http://localhost:5173';
const API_URL = process.env.E2E_API_URL ?? 'http://localhost:8000/api';
const FRONTEND_PORT = new URL(BASE_URL).port || '5173';
const CHROMIUM_EXECUTABLE = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE;

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/global-setup.ts',

  // One shared backend database, and a single smoke test for now: run serially.
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },

  reporter: process.env.CI
    ? [['list'], ['html', { open: 'never' }]]
    : [['list']],

  use: {
    baseURL: BASE_URL,
    locale: 'en-US',
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },

  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        ...(CHROMIUM_EXECUTABLE
          ? { launchOptions: { executablePath: CHROMIUM_EXECUTABLE } }
          : {}),
      },
    },
  ],

  // Starts the FRONTEND only (see the banner above for the backend).
  webServer: {
    command: `npm run dev -- --host localhost --port ${FRONTEND_PORT} --strictPort`,
    url: BASE_URL,
    // Locally, reuse a dev server you already have running; in CI always start fresh.
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    env: { VITE_API_BASE_URL: API_URL },
  },
});
