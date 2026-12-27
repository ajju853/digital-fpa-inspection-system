/// <reference types="vitest" />
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Dev proxy: /api -> FastAPI backend (default :8000; override with VITE_BACKEND_ORIGIN,
// e.g. http://127.0.0.1:8001 when :8000 is taken by another service).
// DEF-007: 127.0.0.1, not localhost — on Windows localhost often resolves
// to IPv6 ::1 first while uvicorn binds IPv4, causing proxy delays/failures.
const backend = process.env.VITE_BACKEND_ORIGIN || 'http://127.0.0.1:8000';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': { target: backend, changeOrigin: true } },
  },
  preview: { port: 4173, proxy: { '/api': { target: backend, changeOrigin: true } } },
  test: { css: true },
  build: {
    chunkSizeWarningLimit: 600,
    rollupOptions: {
      output: {
        manualChunks: {
          react: ['react', 'react-dom', 'react-router-dom'],
          query: ['@tanstack/react-query'],
        },
      },
    },
  },
});
