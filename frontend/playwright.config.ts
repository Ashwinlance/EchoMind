import { defineConfig } from '@playwright/test'

// Requires a running backend that serves the built UI: scripts\start.ps1 -NoBrowser
export default defineConfig({
  testDir: './e2e',
  timeout: 180_000,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: process.env.ECHOMIND_URL ?? 'http://127.0.0.1:8765',
    viewport: { width: 1440, height: 900 },
    colorScheme: 'dark',
    permissions: ['clipboard-read', 'clipboard-write'],
  },
})
