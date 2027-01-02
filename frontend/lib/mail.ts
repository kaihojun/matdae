import type { ReconciliationDetail, ResultLine } from "./api";
import { formatNumber } from "./format";
import { CHECKS, decision } from "./results";
import { current, fullName, LINE_FIELDS } from "./values";

const [, , QUANTITY, UNIT, PRICE, AMOUNT] = LINE_FIELDS;

/** 문의로 표시한 항목을 모아 정해진 틀로 만든다. AI를 쓰지 않는다. */
export function draftMail(found: ReconciliationDetail): { subject: string; body: string } | null {
  const asked = found.lines.filter((line) => decision(line) === "INQUIRE");
  if (asked.length === 0) return null;
  const { order, statement } = found;
  const orderNo = order.order_no ?? order.document_no;
  const papers = [
    orderNo && `발주번호: ${orderNo}`,
    statement?.document_no && `거래명세서 번호: ${statement.document_no}`,
    statement?.document_date && `거래명세서 날짜: ${statement.document_date}`,
  ].filter(Boolean);
  const supplier = statement?.supplier ?? order.supplier;
  const buyer = order.buyer ?? statement?.buyer;
  return {
    subject: `${orderNo ? `[${orderNo}] ` : ""}거래명세서 확인 부탁드립니다`,
    body: [
      `안녕하세요${supplier ? `, ${supplier} 담당자님` : ""}.`,
      buyer && `${buyer}입니다.`,
      "",
      "보내 주신 거래명세서를 발주서와 비교해 보니 아래 내용이 달라 확인을 부탁드립니다.",
      "",
      ...papers,
      ...(papers.length ? [""] : []),
      ...asked.map((line, i) => `${i + 1}. ${describe(line, found)}`),
      "",
      "확인하신 뒤 회신 부탁드립니다.",
      "감사합니다.",
    ]
      .filter((text) => text !== null && text !== undefined)
      .join("\n"),
  };
}

function describe(line: ResultLine, found: ReconciliationDetail): string {
  const { order_line: order, statement_line: statement } = line;
  if (line.kind === "DOCUMENT") {
    const paper = line.document_id === found.order.id ? "발주서" : "거래명세서";
    if (!line.amount_check || line.expected === null || line.actual === null) {
      return `${paper}의 합계 금액을 확인할 수 없습니다.`;
    }
    return `${paper}의 ${CHECKS[line.amount_check]} 다릅니다. 계산한 값은 ${formatNumber(line.expected)}, 적힌 값은 ${formatNumber(line.actual)}입니다.`;
  }
  if (!statement && order) {
    return `${fullName(order)}: 발주했지만 거래명세서에 없습니다. (발주 수량 ${current(order, QUANTITY) || "미기재"})`;
  }
  if (!order && statement) {
    return `${fullName(statement)}: 거래명세서에 있지만 발주서에 없습니다. (수량 ${current(statement, QUANTITY) || "미기재"})`;
  }
  if (!order || !statement) return "";
  const different = (field: typeof QUANTITY) =>
    `${field.name}: 발주서 ${current(order, field) || "미기재"}, 거래명세서 ${current(statement, field) || "미기재"}`;
  const reasons = [
    line.codes.includes("QTY_DIFF") && different(QUANTITY),
    line.codes.includes("PRICE_DIFF") && different(PRICE),
    line.codes.includes("UNIT_CHECK") && different(UNIT),
    line.codes.includes("AMOUNT_ERROR") &&
      `수량과 단가를 곱한 값이 금액과 다름: 거래명세서 수량 ${current(statement, QUANTITY)}, 단가 ${current(statement, PRICE)}, 금액 ${current(statement, AMOUNT)}`,
    ...line.unchecked.map((name) => {
      const field = LINE_FIELDS.find((f) => f.key === name);
      return field && different(field);
    }),
  ].filter(Boolean);
  return `${fullName(statement)}\n   ${reasons.join("\n   ")}`;
}
