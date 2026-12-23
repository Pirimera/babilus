import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The console listener of a local gateway. The browser's Origin passes through unchanged.
const gateway = process.env.CONSOLE_API ?? "http://127.0.0.1:3082";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { license: { fileName: "licenses.md" } },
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
