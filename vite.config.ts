import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const apiProxy = process.env.QA_STUDIO_API_PROXY || 'http://127.0.0.1:4171';

export default defineConfig({
  root: 'web',
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': apiProxy,
      '/artifacts': apiProxy,
      '/demo': apiProxy,
    },
  },
  build: { outDir: '../web-dist', emptyOutDir: true },
});
