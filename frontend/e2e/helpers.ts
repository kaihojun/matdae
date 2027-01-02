import path from "node:path";
import { expect, type Page } from "@playwright/test";

const SAMPLES = path.resolve(__dirname, "../../samples");
export const sample = (set: string, file: "purchase_order" | "delivery_statement") =>
  path.join(SAMPLES, set, `${file}.pdf`);

/** 두 서류를 올려 대조 결과 화면까지 간다. */
export async function compare(page: Page, set: string) {
  await page.goto("/upload");
  await page.getByLabel("발주서 파일").setInputFiles(sample(set, "purchase_order"));
  await page.getByLabel("거래명세서 파일").setInputFiles(sample(set, "delivery_statement"));
  await page.getByRole("button", { name: "2장 올리고 읽기" }).click();
  await page.getByRole("button", { name: "두 서류 대조하기" }).click();
  await expect(page).toHaveURL(/\/reconciliations\/\d+$/);
  await expect(page.getByTestId("remaining")).toHaveText(/^확인할 항목 \d+개$/);
}

export const row = (page: Page, name: string) =>
  page.locator("button[data-row]").filter({ hasText: name });
export const remaining = (page: Page, count: number) =>
  expect(page.getByTestId("remaining")).toHaveText(`확인할 항목 ${count}개`);
