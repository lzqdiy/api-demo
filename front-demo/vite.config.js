import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const proxy = {
  '^/(add|calculations|api)(/|[?]|$)': {
    target: process.env.API_TARGET || 'http://127.0.0.1:8000',
  },
}

export default defineConfig({
  plugins: [vue()],
  server: { host: '127.0.0.1', proxy },
  preview: { host: '127.0.0.1', proxy },
})
