import { defineConfig } from "vitest/config";
import { version } from "./package.json";

export default defineConfig({
  define: { __VERSION__: JSON.stringify(version) },
  build: {
    target: "es2020",
    // one classic script: works from any <script> tag, with or without type="module"
    lib: { entry: "src/main.tsx", formats: ["iife"], name: "AdeyWidget", fileName: () => "index.js" },
  },
  test: { environment: "jsdom" },
});
