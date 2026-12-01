import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Served by the Python engine at /app/. `npm run dev` proxies the API to an engine started with
// `cos app --no-browser` (log in once at the printed link on port 8765 so the cookie is set).
export default defineConfig({
  base: "/app/",
  plugins: [react()],
  build: {
    outDir: "../src/chief_of_staff/webui",
    emptyOutDir: true,
    modulePreload: { polyfill: false },
    sourcemap: false,
  },
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8765", "/audit": "http://127.0.0.1:8765", "/login": "http://127.0.0.1:8765" },
  },
});
