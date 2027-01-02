import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// npm run dev   -> http://localhost:5173 with hot reload; /api calls go to the Python server on :8000
// npm run build -> writes the finished app into ../static, which `python server.py` serves
// "Last update on" on the sign-in page: the day of this build (on Vercel: the day it was deployed), in Indian time
const updated = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Kolkata' }).format(new Date());

export default defineConfig({
  define: { 'import.meta.env.VITE_UPDATED': JSON.stringify(updated) },
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': 'http://localhost:' + (process.env.API_PORT || 8000) },
  },
  build: {
    outDir: '../static',
    emptyOutDir: true,
  },
});
