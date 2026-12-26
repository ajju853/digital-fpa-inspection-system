import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
// Dev proxy: /api -> FastAPI backend (default :8000; override with VITE_BACKEND_ORIGIN,
// e.g. http://localhost:8001 when :8000 is taken by another service).
const backend = process.env.VITE_BACKEND_ORIGIN || 'http://localhost:8000';
export default defineConfig({
    plugins: [react()],
    server: {
        port: 5173,
        proxy: { '/api': { target: backend, changeOrigin: true } },
    },
    preview: { port: 4173, proxy: { '/api': { target: backend, changeOrigin: true } } },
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
