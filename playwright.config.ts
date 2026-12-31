import { defineConfig, devices } from '@playwright/test';

const port = Number(process.env.SITE_PORT ?? 4173);
const python = process.env.PYTHON ?? 'python';

export default defineConfig({
  testDir: 'e2e',
  workers: 1,
  forbidOnly: !!process.env.CI,
  reporter: 'line',
  use: { ...devices['Desktop Chrome'], baseURL: `http://127.0.0.1:${port}` },
  webServer: {
    command: `${python} -m bench.site --out dist && ${python} -m http.server ${port} --bind 127.0.0.1 --directory dist`,
    port,
    reuseExistingServer: false,
  },
});
