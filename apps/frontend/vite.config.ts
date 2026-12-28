import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const tradingEngineProxy = {
  target: "http://localhost:8000",
  changeOrigin: true,
};

const backendProxy = {
  target: "http://localhost:8080",
  changeOrigin: true,
};

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5173,
    proxy: {
      // These routes are implemented directly by the Python trading engine.
      "/api/v1/market-data": tradingEngineProxy,
      "/api/v1/provider-instrument-masters": tradingEngineProxy,
      "/api/v1/contracts/select-option": tradingEngineProxy,
      // All remaining API routes are served through the Spring Boot gateway.
      "/api": backendProxy,
    },
  },
});
