import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The build is shipped inside the Python package and served by `modumap serve`.
// In dev, `/data/*` is proxied to a running `modumap serve --no-open` (port 7420).
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: {
    outDir: "../src/modumap/web_dist",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    chunkSizeWarningLimit: 700,
  },
  server: {
    port: 5173,
    proxy: { "/data": "http://127.0.0.1:7420" },
  },
});
