import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 개발 서버는 3000에서 뜨고, /api 요청은 파이썬 API(8000)로 넘긴다.
// 프록시를 쓰므로 API 쪽에 CORS 설정이 필요 없다.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
});
