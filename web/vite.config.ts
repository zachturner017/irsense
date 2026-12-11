import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Built files go to web/dist, which the Python server serves; everything is bundled (no CDN).
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false, chunkSizeWarningLimit: 800 },
  server: {
    proxy: { "/api": { target: "http://127.0.0.1:8000", ws: true } },
  },
});
