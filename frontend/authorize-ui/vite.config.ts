import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Paths are relative to this file's directory (Vite's `root`), which is also the
// cwd for `npm run build` locally and in the Docker frontend stage.
//
// The Python middleware serves this bundle from /authorize-assets/ and only
// whitelists two fixed filenames, so content hashes must stay off.
export default defineConfig({
  plugins: [react()],
  base: "/authorize-assets/",
  build: {
    // Preserve Vite 7's browser support when upgrading the bundler.
    target: ["chrome107", "edge107", "firefox104", "safari16"],
    outDir: "../../internal/transport/mcp/static/authorize",
    emptyOutDir: true,
    cssCodeSplit: false,
    modulePreload: { polyfill: false },
    rolldownOptions: {
      // A JS entry (not index.html) keeps the build from emitting an HTML file
      // into the asset directory; index.html is only used by `npm run dev`.
      input: "src/main.tsx",
      output: {
        format: "es",
        entryFileNames: "authorize.js",
        chunkFileNames: "authorize.js",
        assetFileNames: "authorize[extname]",
      },
    },
  },
});
