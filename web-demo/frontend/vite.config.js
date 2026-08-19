import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// localhost:3000에서 확인하는 것이 목표이므로 Vite 기본 포트(5173) 대신 3000을 사용한다.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
  },
});
