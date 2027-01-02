"use client";

import Link from "next/link";
import { useState } from "react";
import {
  type DocumentSummary,
  errorText,
  type Reconciliation,
  type ReconciliationStatus,
  send,
  TYPE_NAMES,
} from "@/lib/api";
import { formatTime } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { DeleteButton } from "./delete-button";

const PAGE = 50;
const MAX = 200; // API가 한 번에 주는 최대 개수

const STATUS: Record<ReconciliationStatus, { text: string; style: string }> = {
  WAITING: { text: "거래명세서 기다리는 중", style: "text-sub" },
  PROCESSING: { text: "비교하는 중", style: "text-sub" },
  NEEDS_REVIEW: { text: "확인 필요", style: "text-warn font-bold" },
  MATCHED: { text: "모두 일치", style: "text-ok" },
  COMPLETED: { text: "확인 완료", style: "text-sub" },
  FAILED: { text: "비교 실패", style: "text-warn font-bold" },
};

/** 항목은 다 처리했고 확인 완료만 누르면 되는 대조. */
const READY = { text: "완료 누르기 전", style: "text-brand font-bold" };

const statusOf = (item: Reconciliation) =>
  item.status === "NEEDS_REVIEW" && item.remaining === 0 ? READY : STATUS[item.status];

const DOCUMENT_STATUS = { PROCESSING: "읽는 중", EXTRACTED: "읽기 완료", FAILED: "읽기 실패" };

const working = (items: { status: string }[]) => items.some((x) => x.status === "PROCESSING");

export function Overview() {
  const [limit, setLimit] = useState(PAGE);
  const [failed, setFailed] = useState<string | null>(null);
  const results = useApi<Reconciliation[]>(`/reconciliations?limit=${limit}`, working);
  const documents = useApi<DocumentSummary[]>(`/documents?unused=true&limit=${MAX}`, working);
  const error = failed ?? results.error ?? documents.error;

  async function compareAgain(id: number) {
    setFailed(null);
    try {
      await send("POST", `/reconciliations/${id}/retry`);
    } catch (reason) {
      setFailed(errorText(reason));
    }
    results.reload();
  }

  function reloadAll() {
    setFailed(null);
    results.reload();
    documents.reload();
  }

  return (
    <>
      <div className="mb-4 flex items-center justify-between">
        <h1 className="text-xl font-bold">대조 목록</h1>
        <Link href="/upload" className="btn-main">
          서류 올리기
        </Link>
      </div>
      {error && (
        <div role="alert" className="notice mb-4 flex items-center justify-between gap-4">
          {error}
          <button type="button" className="btn text-ink" onClick={reloadAll}>
            다시 불러오기
          </button>
        </div>
      )}
      {results.data ? (
        <Results items={results.data} onRetry={compareAgain} onDeleted={reloadAll} />
      ) : (
        !results.error && <p role="status">불러오는 중입니다</p>
      )}
      {results.data?.length === limit && limit < MAX && (
        <button type="button" className="btn mt-3" onClick={() => setLimit(limit + PAGE)}>
          더 보기
        </button>
      )}
      {documents.data && documents.data.length > 0 && <Unused items={documents.data} onDeleted={reloadAll} />}
    </>
  );
}

function supplierOf(item: Reconciliation): string {
  return item.order.supplier ?? item.statement?.supplier ?? "거래처 없음";
}

function Results({
  items,
  onRetry,
  onDeleted,
}: {
  items: Reconciliation[];
  onRetry: (id: number) => void;
  onDeleted: () => void;
}) {
  if (items.length === 0) {
    return (
      <div className="border border-line bg-white px-5 py-12 text-center">
        <p className="font-bold">아직 대조한 서류가 없습니다</p>
        <p className="text-sub">발주서와 거래명세서를 올리면 다른 부분을 찾아 보여줍니다.</p>
      </div>
    );
  }
  return (
    <div className="overflow-x-auto border border-line bg-white">
      <table className="w-full min-w-[720px]">
        <thead className="border-b border-line text-left text-[13px] text-sub">
          <tr>
            <th className="px-4 py-2 font-normal">거래처</th>
            <th className="px-4 py-2 font-normal">발주번호</th>
            <th className="px-4 py-2 font-normal">상태</th>
            <th className="num px-4 py-2 font-normal">확인할 항목</th>
            <th className="num px-4 py-2 font-normal">만든 때</th>
            <td />
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.id} className="border-b border-line last:border-b-0">
              <td className="px-4 py-3 font-semibold">
                {item.status === "WAITING" ? (
                  supplierOf(item)
                ) : (
                  <Link href={`/reconciliations/${item.id}`} className="text-brand underline">
                    {supplierOf(item)}
                  </Link>
                )}
              </td>
              <td className="px-4 py-3">{item.order.order_no ?? "번호 없음"}</td>
              <td className="px-4 py-3">
                <span className={statusOf(item).style}>{statusOf(item).text}</span>
                {item.status === "WAITING" && (
                  <Link
                    href={`/upload?order=${item.order.id}`}
                    className="ml-3 text-brand underline"
                  >
                    거래명세서 올리기
                  </Link>
                )}
                {item.status === "FAILED" && (
                  <button
                    type="button"
                    className="ml-3 text-brand underline"
                    onClick={() => onRetry(item.id)}
                  >
                    다시 비교
                  </button>
                )}
                {item.error && <p className="text-[13px] text-sub">{item.error}</p>}
              </td>
              <td className="num px-4 py-3">
                {item.status === "NEEDS_REVIEW" ? `${item.remaining}개` : "-"}
              </td>
              <td className="num px-4 py-3 text-sub">{formatTime(item.created_at)}</td>
              <td className="py-3 pr-4 text-right">
                {item.status !== "PROCESSING" && (
                  <DeleteButton
                    path={`/reconciliations/${item.id}`}
                    name={`${supplierOf(item)} 대조`}
                    title="이 대조를 삭제할까요?"
                    onDeleted={onDeleted}
                  >
                    <p className="mb-2 font-semibold">
                      {supplierOf(item)} · {item.order.order_no ?? "번호 없음"}
                    </p>
                    <p>
                      대조 결과와 처리 기록이 지워지고 되돌릴 수 없습니다. 올린 서류는 남아 다시 대조할 수
                      있습니다.
                    </p>
                  </DeleteButton>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Unused({ items, onDeleted }: { items: DocumentSummary[]; onDeleted: () => void }) {
  return (
    <section className="mt-8">
      <h2 className="mb-2 font-bold">아직 대조하지 않은 서류 {items.length}개</h2>
      <ul className="border border-line bg-white">
        {items.map((item) => (
          <li
            key={item.id}
            className="flex items-center justify-between gap-4 border-b border-line px-4 py-3 last:border-b-0"
          >
            <div className="min-w-0">
              <p className="break-all">
                <span className="mr-2 text-sub">{TYPE_NAMES[item.doc_type]}</span>
                {item.original_name}
              </p>
              <p className={item.status === "FAILED" ? "text-[13px] text-warn" : "text-[13px] text-sub"}>
                {DOCUMENT_STATUS[item.status]}
                {item.error && `: ${item.error}`}
              </p>
            </div>
            <div className="flex shrink-0 gap-2">
              <Link
                href={`/upload?${item.doc_type === "purchase_order" ? "order" : "statement"}=${item.id}`}
                className="btn"
                aria-label={`${item.original_name} 열기`}
              >
                열기
              </Link>
              {item.status !== "PROCESSING" && (
                <DeleteButton
                  path={`/documents/${item.id}`}
                  name={item.original_name}
                  title="이 서류를 삭제할까요?"
                  onDeleted={onDeleted}
                >
                  <p className="mb-2 font-semibold break-all">
                    {TYPE_NAMES[item.doc_type]} · {item.original_name}
                  </p>
                  <p>원본 파일과 읽은 값이 지워지고 되돌릴 수 없습니다.</p>
                </DeleteButton>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
