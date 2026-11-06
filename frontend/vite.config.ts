import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const BACKEND = process.env.ECHOMIND_BACKEND ?? 'http://127.0.0.1:8765'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    host: '127.0.0.1',
    proxy: {
      // trailing slash: '/api' alone would also capture the page routes /api-docs and /api-playground
      '/api/': { target: BACKEND, changeOrigin: false },
      '/ws': { target: BACKEND.replace('http', 'ws'), ws: true },
      '/docs': { target: BACKEND },
      '/openapi.json': { target: BACKEND },
    },
  },
  build: { outDir: 'dist', chunkSizeWarningLimit: 1200 },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
  },
})
