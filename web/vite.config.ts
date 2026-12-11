import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// KaTeX's stylesheet lists woff2, woff and ttf for every font; every browser this app supports reads
// woff2, so drop the other two and bundle a third of the bytes.
function katexWoff2Only(): Plugin {
  return {
    name: "katex-woff2-only",
    enforce: "pre",
    transform(code, id) {
      if (!/katex(\.min)?\.css$/.test(id.split("?")[0])) return null;
      return code.replace(/,\s*url\([^)]*\.woff\)\s*format\("woff"\)/g, "").replace(/,\s*url\([^)]*\.ttf\)\s*format\("truetype"\)/g, "");
    },
  };
}

// Built files go to web/dist, which the Python server serves; everything is bundled (no CDN).
export default defineConfig({
  plugins: [katexWoff2Only(), react()],
  base: "./",
  // fonts as files, never data: URLs (the page CSP allows fonts from self only)
  build: {
    outDir: "dist", emptyOutDir: true, sourcemap: false, chunkSizeWarningLimit: 800,
    assetsInlineLimit: (file: string) => (file.endsWith(".woff2") ? false : undefined),
  },
  server: {
    proxy: { "/api": { target: "http://127.0.0.1:8000", ws: true } },
  },
});
