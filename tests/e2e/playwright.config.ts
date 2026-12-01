import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.ts",
  workers: 1,
  timeout: 60000,
  use: {
    baseURL: process.env.BASE_URL,
    viewport: { width: 1440, height: 900 },
    headless: true,
  },
});
