import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The website talks only to the job store. In dev, /api/* is proxied to it
// so the browser never needs CORS. Set VITE_USE_MOCK=false to use it.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // The three.js intro is one lazily loaded ~620 kB chunk; it never blocks the first paint.
  build: { chunkSizeWarningLimit: 700 },
  server: {
    proxy: {
      '/api': {
        target: process.env.JOBSTORE_URL ?? 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
