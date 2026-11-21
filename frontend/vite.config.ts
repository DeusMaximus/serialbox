import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

import { API_PORT, WEB_PORT } from "./devPorts.ts";

// The app calls the API under /api; in dev Vite proxies that to the backend
// (stripping the prefix: the API serves at root). The bundled nginx does the
// same in the web image.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // The port asked for or none: Vite's default is to take the next free one,
    // and a dev server on a port nobody named is one Playwright cannot find and
    // another checkout's run can (devPorts.ts).
    port: WEB_PORT,
    strictPort: true,
    proxy: {
      "/api": {
        target: `http://127.0.0.1:${API_PORT}`,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    // Narrower than the default glob on purpose: that one also matches
    // `e2e/*.spec.ts`, which are Playwright tests and can only run under
    // `npm run test:e2e`. Unit tests live beside the code they cover.
    include: ["src/**/*.test.ts"],
  },
});
