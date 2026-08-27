import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// The backend the dev-server proxies to. In Docker Compose this is the `api`
// service; on the host it defaults to localhost:8000.
const apiTarget = process.env.VITE_API_TARGET ?? 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    // In the dev container the source is a bind mount; native inotify events don't
    // always cross the Docker-for-Mac boundary, so opt into polling there (set via
    // VITE_USE_POLLING in docker-compose). Host-native `npm run dev` and CI leave
    // it off to avoid the polling CPU cost.
    watch:
      process.env.VITE_USE_POLLING === 'true'
        ? { usePolling: true, interval: 200 }
        : undefined,
    // Same-origin proxy: the browser only ever talks to the dev server, so the
    // Phase 2 SameSite cookie / Origin checks need no loosening. changeOrigin is
    // false so the browser's Origin header reaches the backend unchanged (it must
    // match BACKEND_CORS_ORIGINS for the WebSocket handshake to be accepted).
    proxy: {
      '/api': { target: apiTarget, changeOrigin: false },
      '/ws': { target: apiTarget, ws: true, changeOrigin: false },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: './src/test/setup.ts',
    css: false,
    restoreMocks: true,
  },
})
