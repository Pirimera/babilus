import { readFileSync } from "node:fs";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The console listener of a local gateway. The browser's Origin passes through unchanged.
const gateway = process.env.CONSOLE_API ?? "http://127.0.0.1:3082";

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    {
      name: "font-licenses",
      apply: "build",
      buildStart() {
        // CSS imports are outside Vite's JavaScript dependency license report.
        for (const font of ["figtree", "jetbrains-mono"]) {
          const license = new URL("./node_modules/@fontsource-variable/" + font + "/LICENSE", import.meta.url);
          this.emitFile({ type: "asset", fileName: "assets/" + font + "-LICENSE.txt", source: readFileSync(license) });
        }
      },
    },
  ],
  build: {
    license: { fileName: "licenses.md" },
    // The console only permits same-origin fonts, including small Unicode subsets.
    assetsInlineLimit: (path) => path.endsWith(".woff2") ? false : undefined,
  },
  server: {
    host: "127.0.0.1",
    // CONSOLE_ORIGIN names this exact port.
    port: 5173,
    strictPort: true,
    proxy: { "/v1": gateway, "/ready": gateway },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
  },
});
