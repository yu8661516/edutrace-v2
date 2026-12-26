import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 前端开发服务器把 /api 代理到 FastAPI 后端（默认 127.0.0.1:8000）
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
