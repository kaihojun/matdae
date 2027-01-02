import { expect, test } from "@playwright/test";
import { compare, sample } from "./helpers";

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

test("샘플만 올리도록 안내하고 하루 한도를 넘으면 이유를 알려준다", async ({ page }) => {
  const reason = "오늘 읽을 수 있는 서류를 모두 읽었습니다. 한국 시각 자정이 지나면 다시 쓸 수 있습니다";
  await page.route("**/api/documents", (route) =>
    route.fulfill({ status: 429, json: { detail: reason } }),
  );
  await page.goto("/upload");
  await expect(page.getByText("샘플 서류만 올려주세요")).toBeVisible();
  await expect(page.getByRole("link", { name: "샘플 서류 받기" })).toBeVisible();
  await page.getByLabel("발주서 파일").setInputFiles(sample("check/baseline", "purchase_order"));
  await page.getByRole("button", { name: "1장 올리고 읽기" }).click();
  await expect(page.getByText(reason)).toBeVisible();
  // 고른 파일이 남아 있어 나중에 다시 누를 수 있다
  await expect(page.getByRole("button", { name: "1장 올리고 읽기" })).toBeEnabled();
});

test("다른 브라우저에서는 내 서류가 보이지 않는다", async ({ page, browser }) => {
  await compare(page, "check/baseline");
  const result = page.url();
  const source = await page.request.get("/api/documents");
  const [{ id }] = await source.json();
  const file = `/api/documents/${id}/file`;
  expect((await page.request.get(file)).status()).toBe(200);

  const other = await (await browser.newContext()).newPage();
  for (const visited of [false, true]) {
    if (visited) expect((await other.request.post("/api/visitor")).status()).toBe(204);
    await other.goto("/");
    await expect(other.getByText("아직 대조한 서류가 없습니다")).toBeVisible();
    await other.goto(result);
    await expect(other.getByText("대조가 없습니다")).toBeVisible();
    for (const path of [file, `/api${new URL(result).pathname}/export`]) {
      expect((await other.request.get(path)).status()).toBe(404);
    }
  }
  await other.context().close();

  await page.reload(); // 내 브라우저에서는 이어진다
  await expect(page.getByTestId("remaining")).toHaveText(/^확인할 항목 \d+개$/);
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

test("대조를 삭제하면 서류가 남고, 서류도 삭제할 수 있다", async ({ page }) => {
  await compare(page, "check/baseline");
  const result = page.url();
  await page.getByRole("link", { name: "목록" }).click();
  await expect(page.getByRole("row").nth(1)).toContainText("확인 필요");
  const remove = page.getByRole("button", { name: "샘플볼트 B 대조 삭제" });
  const confirm = page.getByRole("button", { name: "삭제하기" });

  await remove.click();
  await page.getByRole("button", { name: "취소" }).click();
  await expect(remove).toBeVisible(); // 취소하면 그대로다

  await remove.click();
  await confirm.click();
  await expect(page.getByText("아직 대조한 서류가 없습니다")).toBeVisible();
  await expect(page.getByText("아직 대조하지 않은 서류 2개")).toBeVisible();

  await page.getByRole("button", { name: "purchase_order.pdf 삭제" }).click();
  await confirm.click();
  await expect(page.getByText("아직 대조하지 않은 서류 1개")).toBeVisible();
  await page.getByRole("button", { name: "delivery_statement.pdf 삭제" }).click();
  await confirm.click();
  await expect(page.getByText(/아직 대조하지 않은 서류/)).toHaveCount(0);

  await page.goto(result);
  await expect(page.getByText("대조가 없습니다")).toBeVisible();
});

test("읽은 값을 표에서 고치면 AI가 읽은 값도 함께 보인다", async ({ page }) => {
  await page.goto("/upload");
  await page.getByLabel("발주서 파일").setInputFiles(sample("check/baseline", "purchase_order"));
  await page.getByRole("button", { name: /올리고 읽기/ }).click();
  await expect(page.getByText("품목 4개")).toBeVisible();

  const edit = page.getByRole("button", { name: "1번째 품목 고치기" });
  await edit.click();
  await page.getByLabel("수량").fill("120");
  await page.getByLabel("수량").press("Enter");
  await expect(page.getByRole("cell", { name: "120 AI가 읽은 값 100" })).toBeVisible();
  await expect(edit).toBeFocused();

  await page.getByRole("button", { name: "서류 합계 고치기" }).click();
  await page.getByLabel("세액").press("Escape");
  await expect(page.getByRole("button", { name: "서류 합계 고치기" })).toBeFocused();
});
