import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "tests",
  timeout: 200000,
  workers: 1,
  use: {
    channel: process.env.BROWSER_CHANNEL || "msedge",
    baseURL: process.env.APP_URL || "http://127.0.0.1:8027",
  },
});
