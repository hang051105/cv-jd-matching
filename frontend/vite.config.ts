import { defineConfig } from 'vitest/config';
import { loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import tailwind from '@tailwindcss/vite';

export default defineConfig(({mode}) => ({
  plugins: [react(), tailwind()],
  server: { host: '127.0.0.1', port: 5173, strictPort: true,
    proxy: { '/api': { target: loadEnv(mode, '.', 'CVJD_').CVJD_API_PROXY_TARGET || 'http://127.0.0.1:8000', changeOrigin: true, rewrite: path => path.replace(/^\/api/, '') } } },
  // Limit concurrent jsdom environments to keep async UI tests stable on desktop hosts.
  test: { maxWorkers: 2, environment: 'jsdom', setupFiles: ['./src/test/setup.ts'], restoreMocks: true },
}));
