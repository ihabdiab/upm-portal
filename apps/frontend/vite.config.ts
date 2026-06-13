import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev proxies /api -> backend. In prod, Traefik/Nginx routes /api to the backend.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.UPM_API_TARGET || "http://localhost:8000",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        // Split heavy, cacheable vendors out of the app shell. deck.gl + maplibre are
        // already isolated via lazy imports (Explore / MapWidget), so they aren't forced here.
        manualChunks(id: string) {
          if (id.includes("node_modules")) {
            if (id.includes("echarts") || id.includes("zrender")) return "echarts";
            if (id.includes("@mui") || id.includes("@emotion")) return "mui";
          }
        },
      },
    },
  },
});
