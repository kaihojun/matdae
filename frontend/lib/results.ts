import type { DocumentLine, ReviewAction, ResultLine } from "./api";

const CODES: Record<string, string> = {
  QTY_DIFF: "수량 다름",
  PRICE_DIFF: "단가 다름",
  MISSING: "명세서에 없음",
  EXTRA: "발주하지 않은 품목",
  UNIT_CHECK: "단위 확인",
  AMOUNT_ERROR: "금액 계산 확인",
};
const UNREAD: Record<string, string> = { quantity: "수량", unit_price: "단가", amount: "금액" };
export const CHECKS: Record<string, string> = {
  supply_sum: "품목 금액의 합과 공급가액이",
  total: "공급가액과 세액을 더한 값과 합계가",
  tax: "공급가액의 10%와 세액이",
};
const DONE: Partial<Record<ReviewAction, string>> = { APPROVE: "승인함", INQUIRE: "문의함" };

/** 확인할 이유. 비어 있으면 일치한 품목이다. */
export function notes(line: ResultLine): string[] {
  if (line.kind === "CANDIDATE") return ["같은 품목인가요?"];
  if (line.kind === "DOCUMENT") {
    return [line.amount_check ? "합계 계산 확인" : "합계를 확인하지 못함"];
  }
  return [
    ...line.codes.filter((code) => code !== "MATCH").map((code) => CODES[code] ?? code),
    ...line.unchecked.map((name) => `${UNREAD[name] ?? name} 비어 있음`),
  ];
}

/** 마지막으로 승인했는지 문의했는지. */
export function decision(line: ResultLine): "APPROVE" | "INQUIRE" | null {
  const last = line.reviews.filter((r) => r.action in DONE).at(-1)?.action;
  return last === "APPROVE" || last === "INQUIRE" ? last : null;
}

export function decisionName(line: ResultLine): string {
  const action = decision(line);
  return (action && DONE[action]) ?? "";
}

const REASONS: Partial<Record<ReviewAction, string>> = {
  APPROVE: "승인 이유",
  INQUIRE: "문의 이유",
  CORRECT: "고친 이유",
};

/** 마지막으로 적은 이유. 어떤 처리를 하며 적었는지 함께 보여준다. */
export function lastReason(line: ResultLine): string | null {
  const last = line.reviews.filter((review) => review.reason).at(-1);
  return last ? `${REASONS[last.action] ?? "남긴 이유"}: ${last.reason}` : null;
}

/** 다시 비교해 번호가 바뀌어도 같은 항목을 알아보는 이름. */
export function keyOf(line: ResultLine): string {
  return [
    line.kind,
    line.order_line?.id ?? "",
    line.statement_line?.id ?? "",
    line.document_id ?? "",
    line.amount_check ?? "",
  ].join("-");
}

const URGENCY = { CANDIDATE: 0, RESULT: 1, DOCUMENT: 2 };

export function group(lines: ResultLine[]) {
  const todo = lines
    .filter((line) => line.needs_action)
    .sort((a, b) => URGENCY[a.kind] - URGENCY[b.kind]);
  const rest = lines.filter((line) => !line.needs_action);
  return {
    todo,
    handled: rest.filter((line) => notes(line).length > 0),
    same: rest.filter((line) => notes(line).length === 0),
  };
}

/** 아직 상대와 이어지지 않은 품목. */
export function unlinked(all: DocumentLine[], lines: ResultLine[], side: "order" | "statement") {
  const linked = new Set(
    lines
      .filter((line) => line.kind === "RESULT" && line.order_line && line.statement_line)
      .map((line) => line[`${side}_line`]!.id),
  );
  return all.filter((line) => !linked.has(line.id));
}
