import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

function readLocalDevToken(): string {
  if (process.env.VITE_KADVORA_TOKEN) return process.env.VITE_KADVORA_TOKEN.trim();
  const dataDir = process.env.KADVORA_PM_DATA_DIR || path.join(os.homedir(), ".local", "share", "kadvora-pm");
  const tokenPath = path.join(dataDir, "hub.token");
  try {
    return fs.readFileSync(tokenPath, "utf-8").trim();
  } catch {
    return "";
  }
}

export default defineConfig(({ command }) => {
  const isDemo = process.env.VITE_DEMO_MODE === "true";
  const basePath = process.env.VITE_BASE_PATH || "/";
  const outDir = process.env.VITE_OUT_DIR
    ? path.resolve(__dirname, process.env.VITE_OUT_DIR)
    : path.resolve(__dirname, "../backend/src/kadvora_pm/static");

  return {
    base: basePath,
    plugins: [react(), tailwindcss()],
    define:
      command === "serve" && !isDemo
        ? { "import.meta.env.VITE_KADVORA_TOKEN": JSON.stringify(readLocalDevToken()) }
        : {},
    server: {
      port: 5173,
      proxy: {
        "/api": {
          target: "http://127.0.0.1:4310",
          changeOrigin: true,
        },
      },
    },
    build: {
      outDir,
      emptyOutDir: true,
    },
  };
});
