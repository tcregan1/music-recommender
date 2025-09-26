import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  server: {
    host: "127.0.0.1",           // open the site on 127.0.0.1, not localhost
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8001", // your FastAPI
        changeOrigin: true,
        secure: false,
        rewrite: (path) => path.replace(/^\/api/, ""),
        // These help cookies work cleanly via the proxy:
        cookieDomainRewrite: "127.0.0.1",
        cookiePathRewrite: "/",
      },
    },
  },
  plugins: [react()],
});
