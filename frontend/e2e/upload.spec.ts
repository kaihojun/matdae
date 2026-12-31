import { expect, test } from "@playwright/test";
import { sample } from "./helpers";

test("거래명세서를 나중에 올린다", async ({ page }) => {
  await page.goto("/upload");
  await page.getByLabel("발주서 파일").setInputFiles(sample("check/baseline", "purchase_order"));
  await page.getByRole("button", { name: "1장 올리고 읽기" }).click();
  await page.getByRole("button", { name: "거래명세서는 나중에 올리기" }).click();
  await page.getByRole("link", { name: "거래명세서 올리기" }).first().click();
  await expect(page.getByText("육각렌치 5mm")).toBeVisible(); // 올려 둔 발주서가 이어진다
});

test("받을 수 없는 파일은 이유를 알려준다", async ({ page }) => {
  const file = (name: string, size: number) => ({
    name,
    mimeType: "application/pdf",
    buffer: Buffer.alloc(size, "0"),
  });
  const MB = 1024 * 1024;
  await page.goto("/upload");
  const order = page.getByLabel("발주서 파일");
  await order.setInputFiles(file("큰 파일.pdf", 10 * MB + 1));
  await expect(page.getByText("큰 파일.pdf: 파일은 10MB까지 올릴 수 있습니다")).toBeVisible();

  // 10MB를 꽉 채운 파일도 중간에서 잘리지 않고 서버의 검사를 받는다
  await order.setInputFiles(file("꽉 찬 파일.pdf", 10 * MB));
  await page.getByRole("button", { name: "1장 올리고 읽기" }).click();
  await expect(page.getByText("파일의 내용이 확장자와 다릅니다")).toBeVisible();
});

test("읽지 못한 서류는 다시 읽을 수 있고 목록에 남는다", async ({ page }) => {
  await page.goto("/upload");
  // 거래명세서를 발주서 자리에 올린다
  await page.getByLabel("발주서 파일").setInputFiles(sample("check/baseline", "delivery_statement"));
  await page.getByRole("button", { name: "1장 올리고 읽기" }).click();
  await expect(page.getByText(/거래명세서로 보입니다/)).toBeVisible();
  await expect(page.getByRole("button", { name: "두 서류 대조하기" })).toBeDisabled();
  const again = page.waitForResponse((r) => r.url().endsWith("/retry"));
  await page.getByRole("button", { name: "다시 읽기" }).click();
  expect((await again).status()).toBe(202);
  await page.getByRole("link", { name: "목록" }).click();
  await expect(page.getByText(/읽기 실패: .*거래명세서로 보입니다/).first()).toBeVisible();
});

test("비어 있을 때와 서버가 끊겼을 때를 알려준다", async ({ page }) => {
  await page.route("**/api/reconciliations?*", (route) => route.fulfill({ json: [] }));
  await page.goto("/");
  await expect(page.getByText("아직 대조한 서류가 없습니다")).toBeVisible();

  await page.unroute("**/api/reconciliations?*");
  await page.route("**/api/reconciliations*", (route) => route.abort());
  await page.reload();
  await expect(page.getByText("서버에 연결하지 못했습니다")).toBeVisible();
  await page.unroute("**/api/reconciliations*");
  await page.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(page.getByText("서버에 연결하지 못했습니다")).toHaveCount(0);

  await page.goto("/reconciliations/999999");
  await expect(page.getByText("대조가 없습니다")).toBeVisible();
});
