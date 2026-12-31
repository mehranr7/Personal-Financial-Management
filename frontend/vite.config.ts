import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import path from "node:path";

export default defineConfig(({ mode }) => ({
  ...(mode === "companion" ? {
    base: "./",
    publicDir: false as const,
    build: {
      outDir: "companion-preview/dist",
      rolldownOptions: { input: path.resolve(import.meta.dirname, "companion.html") },
    },
  } : {}),
  plugins: [react()],
  optimizeDeps: { entries: ["index.html", "companion.html"] },
  resolve: {
    alias: { "@": path.resolve(import.meta.dirname, "./src") },
  },
  server: {
    port: 5173,
    watch: { ignored: ["**/src-tauri/**", "**/companion-preview/dist/**"] },
    proxy: {
      "/api": {
        target: process.env.VITE_API_PROXY_TARGET ?? "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    css: true,
  },
}));
