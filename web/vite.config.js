import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 개발 중에는 Vite가 /api를 상주 서버로 넘긴다. 브라우저 기준 동일 출처라 CORS 설정이 없다.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8765",
    },
  },
});
