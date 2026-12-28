import path from "node:path";
import { defineConfig } from "vite";

export default defineConfig({
  resolve: {
    alias: {
      $lib: path.resolve(__dirname, "src/lib"),
      "$app/environment": path.resolve(__dirname, "src/lib/shims/environment.ts"),
    },
  },
  build: {
    outDir: path.resolve(__dirname, "../src/parrot/server/ui/dist"),
    emptyOutDir: false,
    cssCodeSplit: false,
    lib: {
      entry: path.resolve(__dirname, "src/lib/sdk/agenttalk-widget.ts"),
      name: "ParrotAgentTalk",
      formats: ["iife"],
      fileName: () => "agenttalk.js",
    },
    rollupOptions: {
      output: {
        inlineDynamicImports: true,
      },
    },
  },
});
