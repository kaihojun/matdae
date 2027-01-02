/** API가 주고받는 형식. 금액과 수량은 정확하도록 글자 그대로 다루고 숫자로 바꾸지 않는다. */

export type DocType = "purchase_order" | "delivery_statement";
export type DocumentStatus = "PROCESSING" | "EXTRACTED" | "FAILED";
export type ReconciliationStatus =
  | "WAITING"
  | "PROCESSING"
  | "NEEDS_REVIEW"
  | "MATCHED"
  | "COMPLETED"
  | "FAILED";

export type DocumentSummary = {
  id: number;
  doc_type: DocType;
  status: DocumentStatus;
  error: string | null;
  created_at: string;
  original_name: string;
  document_no: string | null;
  order_no: string | null;
  document_date: string | null;
  supplier: string | null;
  buyer: string | null;
};

export type LineField = "item_name" | "spec" | "quantity" | "unit" | "unit_price" | "amount";
export type TotalField = "supply_amount" | "tax_amount" | "total_amount";

/** AI가 읽은 값과 담당자가 고친 값(corrected_)을 함께 갖는다. */
export type Values<F extends string> = Record<F | `corrected_${F}`, string | null>;

export type DocumentLine = { id: number; position: number; page: number } & Values<LineField>;
export type DocumentDetail = DocumentSummary & Values<TotalField> & { content_type: string; lines: DocumentLine[] };

export type Reconciliation = {
  id: number;
  status: ReconciliationStatus;
  remaining: number;
  error: string | null;
  order: DocumentSummary;
  statement: DocumentSummary | null;
  created_at: string;
};

export type ReviewAction = "APPROVE" | "CORRECT" | "INQUIRE" | "LINK" | "REJECT";

export type ResultLine = {
  id: number;
  kind: "RESULT" | "CANDIDATE" | "DOCUMENT";
  needs_action: boolean;
  codes: string[];
  unchecked: string[];
  order_line: DocumentLine | null;
  statement_line: DocumentLine | null;
  quantity_diff: string | null;
  unit_price_diff: string | null;
  linked_by: "AUTO" | "MANUAL" | null;
  document_id: number | null;
  amount_check: string | null;
  expected: string | null;
  actual: string | null;
  reviews: { id: number; action: ReviewAction; reason: string | null }[];
};

export type ReconciliationDetail = Reconciliation & {
  embedding_error: string | null;
  completed_at: string | null;
  lines: ResultLine[];
};

export type HistoryEntry = {
  created_at: string;
  action: ReviewAction;
  reason: string | null;
  order_line: DocumentLine | null;
  statement_line: DocumentLine | null;
  document_id: number | null;
  changes: { field: string; before: string | null; after: string | null }[];
};

export const TYPE_NAMES: Record<DocType, string> = {
  purchase_order: "발주서",
  delivery_statement: "거래명세서",
};

const NO_SERVER = "서버에 연결하지 못했습니다. 잠시 뒤 다시 시도해 주세요";

/** 실패하면 담당자에게 보여줄 수 있는 말로 오류를 낸다. */
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { cache: "no-store", ...init });
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new Error(NO_SERVER);
  }
  const body: unknown = await response.json().catch(() => null);
  if (response.ok && (body !== null || response.status === 204)) return body as T;
  throw new Error(message(body) ?? NO_SERVER);
}

function message(body: unknown): string | null {
  if (typeof body !== "object" || body === null || !("detail" in body)) return null;
  const { detail } = body;
  if (typeof detail === "string") return detail;
  return "입력한 값을 확인해 주세요";
}

export function send<T>(method: "POST" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
  return api<T>(path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

const MB = 1024 * 1024;

/** 너무 큰 파일은 보내기 전에 알려준다. 나머지 검사는 서버가 한다. */
export function sizeProblem(file: File): string | null {
  if (file.size > 10 * MB) return "파일은 10MB까지 올릴 수 있습니다";
  if (/\.(jpe?g|png)$/i.test(file.name) && file.size > 7_500_000) {
    return "사진은 7.5MB까지 올릴 수 있습니다";
  }
  return null;
}

/** 이 브라우저를 구분할 쿠키를 받는다. 두 장을 함께 올려도 주인이 같도록 올리기 전에 부른다. */
export function enter(): Promise<null> {
  return send("POST", "/visitor");
}

export function uploadDocument(docType: DocType, file: File): Promise<DocumentDetail> {
  const form = new FormData();
  form.set("doc_type", docType);
  form.set("file", file);
  return api("/documents", { method: "POST", body: form });
}

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "처리하지 못했습니다";
}
