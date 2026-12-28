import { defineConfig } from "vite";
import path from "node:path";

export default defineConfig({
  resolve: {
    alias: {
      $lib: path.resolve(__dirname, "src/lib"),
    },
  },
  build: {
    outDir: path.resolve(__dirname, "../src/parrot/server/ui/dist"),
    emptyOutDir: false,
    cssCodeSplit: false,
    lib: {
      entry: path.resolve(__dirname, "src/lib/auth-sdk/entry.ts"),
      name: "ParrotAuthBundle",
      formats: ["iife"],
      fileName: () => "parrot-auth.js",
    },
    rollupOptions: {
      output: {
        inlineDynamicImports: true,
      },
    },
  },
});
