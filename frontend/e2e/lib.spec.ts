import { expect, test } from "@playwright/test";
import { formatNumber } from "../lib/format";
import { locate, type TextPiece } from "../lib/locate";

test("숫자는 값을 바꾸지 않고 쉼표만 넣는다", () => {
  expect(formatNumber("1234567.50")).toBe("1,234,567.5");
  expect(formatNumber("12345678901234567890")).toBe("12,345,678,901,234,567,890");
  expect(formatNumber("-1000")).toBe("-1,000");
  expect(formatNumber("0.10")).toBe("0.1");
});

const piece = (text: string, x: number, y: number, width = 0.1): TextPiece => ({
  text,
  x,
  y,
  width,
  height: 0.01,
});
const line = (y: number, name: string, quantity: string, price: string, amount: string) => [
  piece(name, 0.1, y, 0.2),
  piece(quantity, 0.4, y),
  piece(price, 0.6, y),
  piece(amount, 0.8, y),
];
const wanted = {
  item_name: "볼트 M8",
  spec: null,
  quantity: "100",
  unit_price: "150",
  amount: "15000",
};

test("원본에서 품목 행을 찾는다", () => {
  const page = [
    piece("볼트 M8 납품 안내", 0.1, 0.1, 0.3),
    ...line(0.3, "볼트 M8", "1,100", "150", "115,000"),
    ...line(0.4, "볼트 M8", "100", "150", "15,000"),
  ];
  const box = locate(page, wanted);
  expect(box!.y).toBeLessThan(0.4);
  expect(box!.y + box!.height).toBeGreaterThan(0.41);
  expect(box!.y).toBeGreaterThan(0.39);
});

test("한 곳으로 정해지지 않으면 표시하지 않는다", () => {
  const same = [0.3, 0.4].flatMap((y) => line(y, "볼트 M8", "100", "150", "15,000"));
  expect(locate(same, wanted)).toBeNull();
  expect(locate([piece("볼트 M8", 0.1, 0.1)], wanted)).toBeNull();
  expect(locate([], wanted)).toBeNull();
});

test("품목명이 두 줄로 나뉘면 숫자로 찾는다", () => {
  const page = [
    piece("볼트", 0.1, 0.39),
    piece("M8", 0.1, 0.41),
    ...line(0.4, "", "100", "150", "15,000"),
  ];
  expect(locate(page, wanted)).not.toBeNull();
});
