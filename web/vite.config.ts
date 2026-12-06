import { defineConfig } from "vite";

export default defineConfig({
  server: {
    proxy: {
      "/strategies": {
        target: process.env.OMNIVEX_API_PROXY ?? "http://127.0.0.1:8000",
        changeOrigin: true
      }
    }
  }
});
