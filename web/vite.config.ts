import { defineConfig } from "vite";

const apiTarget = process.env.OMNIVEX_API_PROXY ?? "http://127.0.0.1:8000";

export default defineConfig({
  server: {
    proxy: {
      "/strategies": {
        target: apiTarget,
        changeOrigin: true
      },
      "/v1": {
        target: apiTarget,
        changeOrigin: true
      }
    }
  }
});
