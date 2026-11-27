import { defineConfig, devices } from '@playwright/test'

// Starts the FastAPI backend (127.0.0.1:8330) and the Vite dev server (127.0.0.1:5430) unless already running.
// Needs PostgreSQL (DATABASE_URL). global-setup resets the demo database and seeds the demo tasks.
const PY = process.env.PYTHON ?? 'python'
const BASE_URL = process.env.E2E_BASE_URL ?? 'http://127.0.0.1:5430'

export default defineConfig({
  testDir: '.',
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  globalSetup: './global-setup.ts',
  reporter: [['list'], ['json', { outputFile: 'test-results/results.json' }]],
  use: { baseURL: BASE_URL, trace: 'retain-on-failure', viewport: { width: 1440, height: 950 } },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 950 } } }],
  webServer: process.env.E2E_BASE_URL ? undefined : [
    {
      command: `${PY} -m uvicorn app.main:app --host 127.0.0.1 --port 8330`,
      cwd: '../../backend',
      env: { RATE_LIMIT_PER_MINUTE: '5000' },
      url: 'http://127.0.0.1:8330/api/health',
      reuseExistingServer: true,
      timeout: 60_000,
    },
    {
      command: 'npm run dev -- --port 5430 --strictPort --host 127.0.0.1',
      cwd: '../../frontend',
      url: 'http://127.0.0.1:5430',
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
})
