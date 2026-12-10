import { defineConfig } from 'vite'

const backend = process.env.OBS_API_URL ?? 'http://127.0.0.1:8765'
const proxy = { '/api': { target: backend, ws: true } }

export default defineConfig({
  server: { host: '127.0.0.1', port: 3000, strictPort: true, proxy },
  preview: { host: '127.0.0.1', port: 3000, strictPort: true, proxy },
  build: { chunkSizeWarningLimit: 700 },
})
