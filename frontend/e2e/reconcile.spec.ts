import { expect, test } from "@playwright/test";
import { compare, remaining, row } from "./helpers";

test("기준 예시를 올려 확인 완료까지 처리한다", async ({ page }) => {
  await compare(page, "check/baseline");
  await remaining(page, 2);

  // 고른 품목의 행을 두 원본에서 강조한다
  await expect(row(page, "볼트 M8×30")).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByTestId("mark")).toHaveCount(2);
  await expect(page.getByLabel("거래명세서 원본")).toContainText("1쪽 1번째 품목");

  // 남은 항목이 있으면 완료되지 않고 개수를 알려준다
  await page.getByRole("button", { name: "확인 완료" }).click();
  await expect(page.getByText("처리하지 않은 항목이 2개 있습니다")).toBeVisible();

  await page.getByLabel("이유 (선택)").fill("10개는 다음 주에 받기로 함");
  await page.getByRole("button", { name: "이대로 승인" }).click();
  await remaining(page, 1);

  // 다음 항목이 열린다
  await expect(row(page, "평와셔 M8")).toHaveAttribute("aria-expanded", "true");
  await page.getByRole("button", { name: "거래처에 문의" }).click();
  await expect(page.getByText("모두 확인했습니다")).toBeVisible();

  // 다 처리했지만 완료하지 않은 대조는 목록에서 구분된다
  await page.getByRole("link", { name: "목록" }).click();
  await expect(page.getByRole("row").nth(1)).toContainText("완료 누르기 전");
  await page.getByRole("link", { name: "샘플볼트 B" }).click();

  await page.getByRole("button", { name: "문의 메일 초안" }).click();
  const mail = page.getByLabel("메일 내용");
  await expect(mail).toHaveValue(/와셔 평 M8\n\s+단가: 발주서 30, 거래명세서 35/);
  await expect(mail).not.toHaveValue(/다음 주/); // 승인한 항목과 적어 둔 이유는 넣지 않는다
  await page.getByRole("button", { name: "닫기" }).click();

  await page.getByRole("button", { name: "확인 완료" }).click();
  await expect(page.getByText("확인을 마쳤습니다")).toBeVisible();
  await row(page, "볼트 M8×30").click();
  await expect(page.getByText("승인 이유: 10개는 다음 주에 받기로 함")).toBeVisible();
  await expect(page.getByRole("button", { name: "이대로 승인" })).toHaveCount(0);

  await page.getByText("처리 기록", { exact: true }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "이유: 10개는" })).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Excel 받기" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.xlsx$/);

  await page.getByRole("link", { name: "목록" }).click();
  await expect(page.getByRole("row").nth(1)).toContainText("확인 완료");
});

test("키보드만으로 처리하고 완료한다", async ({ page }) => {
  await compare(page, "check/baseline");
  await page.keyboard.press("ArrowDown");
  await expect(row(page, "평와셔 M8")).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await expect(row(page, "볼트 M8×30")).toBeFocused();

  // 값 고치기를 열었다 닫으면 초점이 돌아온다
  await page.keyboard.press("e");
  await expect(page.getByLabel("품목", { exact: true })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(row(page, "볼트 M8×30")).toBeFocused();

  await page.keyboard.press("a");
  await expect(row(page, "평와셔 M8")).toBeFocused();
  await page.keyboard.press("q");
  await expect(page.getByRole("button", { name: "확인 완료" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByText("확인을 마쳤습니다")).toBeVisible();
});

test("값을 고치면 다시 비교하고, 합계가 맞지 않으면 알려준다", async ({ page }) => {
  await compare(page, "check/baseline");
  await page.getByRole("button", { name: "명세서 값 고치기" }).click();
  await page.getByLabel("수량").fill("백 개");
  await page.getByLabel("수량").press("Enter");
  await expect(page.getByText("입력한 값을 확인해 주세요")).toBeVisible();

  await page.getByLabel("수량").fill("100");
  await page.getByLabel("금액").fill("15,000");
  await page.getByLabel("금액").press("Enter");
  const bolt = page.getByRole("listitem").filter({ has: row(page, "볼트 M8×30") });
  await expect(bolt.getByText("일치")).toBeVisible();
  await expect(bolt.getByText("AI가 읽은 값 90")).toBeVisible();

  await row(page, "거래명세서 합계").click();
  await expect(page.getByText(/계산한 값은 55,000인데 거래명세서에 적힌 값은 53,500/)).toBeVisible();

  // 비우면 AI가 읽은 값으로 돌아간다
  await row(page, "볼트 M8×30").click();
  await page.getByRole("button", { name: "명세서 값 고치기" }).click();
  await page.getByLabel("수량").fill("");
  await page.getByLabel("금액").fill("");
  await page.getByRole("button", { name: "저장" }).click();
  await expect(row(page, "볼트 M8×30")).toContainText("수량 100 → 90");
  await expect(row(page, "거래명세서 합계")).toHaveCount(0);
  await remaining(page, 2);
});

test("후보를 정하고 남은 품목을 직접 연결한다", async ({ page }) => {
  await compare(page, "test/test-02");
  await remaining(page, 6);
  await page.getByRole("button", { name: "같은 품목", exact: true }).click();
  await remaining(page, 5);
  await page.getByRole("button", { name: "다른 품목", exact: true }).click();
  await remaining(page, 6); // 지퍼백과 지퍼팩이 따로 남는다

  await expect(row(page, "모서리보호대")).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByLabel("거래명세서 원본")).toContainText("해당 품목 없음");
  await page.getByRole("button", { name: "직접 연결" }).click();
  await page.getByRole("button", { name: "코너가드 50×50mm", exact: true }).click();
  await remaining(page, 4);
  await row(page, "모서리보호대").click();
  await expect(page.getByText("담당자가 직접 연결한 품목입니다")).toBeVisible();
});
