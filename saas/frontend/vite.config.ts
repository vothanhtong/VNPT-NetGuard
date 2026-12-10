import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: proxy /api sang backend để cùng origin như production (nginx)
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:8000" } },
});
