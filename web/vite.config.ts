import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const here = (path: string) => fileURLToPath(new URL(path, import.meta.url));

// The same build is served at "/" and under a portal path prefix,
// so every emitted URL is relative (base "./").
export default defineConfig({
  base: "./",
  build: {
    outDir: "../src/magnitude_sensitivity/static",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    rollupOptions: {
      input: {
        index: here("./index.html"),
        deterministic: here("./deterministic.html"),
        "array-design": here("./array-design.html"),
      },
    },
  },
  server: {
    // npm run dev: the pages come from Vite, the API from a running
    // "python -m magnitude_sensitivity --no-browser --port 8765".
    proxy: { "/api": "http://127.0.0.1:8765" },
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
