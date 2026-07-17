import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'
import { VitePWA } from 'vite-plugin-pwa'

// Dev: Vite serves the app and proxies /api to FastAPI.
// Prod: FastAPI serves the built dist/ itself (see backend/app/main.py).
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      registerType: 'autoUpdate',
      // Self-hosted fonts (ttf) aren't in the plugin's default glob — without
      // this they'd load fine on first paint but never get shell-precached.
      workbox: {
        globPatterns: ['**/*.{js,css,html,ico,png,svg,ttf}'],
      },
      manifest: {
        name: 'Rally — AI Tennis Memory Coach',
        short_name: 'Rally',
        description: 'A memory-first AI tennis coach that tracks patterns across sessions.',
        display: 'standalone',
        background_color: '#f4efe6',
        theme_color: '#3f8a5e',
        icons: [
          { src: 'icon-192.png', sizes: '192x192', type: 'image/png' },
          { src: 'icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any maskable' },
        ],
      },
    }),
  ],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
