import { defineConfig, devices } from "@playwright/test";

// 먼저 npm run e2e:up으로 테스트용 서버를 켠다
export default defineConfig({
  testDir: "./e2e",
  workers: 1, // 모든 테스트가 DB 하나를 함께 쓴다
  forbidOnly: !!process.env.CI,
  timeout: 45_000,
  expect: { timeout: 7_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://127.0.0.1:3100",
    locale: "ko-KR",
    trace: "retain-on-failure",
  },
});
