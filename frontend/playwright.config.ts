import { defineConfig, devices } from '@playwright/test'

/**
 * Playwright E2E configuration (Phase 12).
 *
 * Prerequisites:
 *   1. Backend running:   python manage.py runserver   (API on :8000)
 *   2. Demo data seeded:  python manage.py seed_tenants
 *      (accounts use password "Str0ng!Passw0rd")
 *   3. Browsers installed once: npx playwright install chromium
 *
 * The config starts the Vite dev server itself; it proxies /api -> :8000.
 */
export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  expect: { timeout: 10_000 },
  fullyParallel: true,
  retries: process.env.CI ? 1 : 0,
  reporter: [['list']],
  use: {
    baseURL: 'http://localhost:5173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: 'npm run dev -- --port 5173 --strictPort',
    url: 'http://localhost:5173',
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
})
