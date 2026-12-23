import { defineConfig } from "vite";

export default defineConfig({
  root: "frontend",
  server: {
    host: "127.0.0.1",
    proxy: {
      "/api": "http://127.0.0.1:5000"
    }
  },
  build: {
    outDir: "dist",
    emptyOutDir: true
  }
});
