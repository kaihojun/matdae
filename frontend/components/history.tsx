"use client";

import { useState } from "react";
import type { HistoryEntry, ReviewAction } from "@/lib/api";
import { formatNumber, formatTime } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { fullName, LINE_FIELDS, TOTAL_FIELDS } from "@/lib/values";

const ACTIONS: Record<ReviewAction, string> = {
  APPROVE: "승인",
  CORRECT: "값 고침",
  INQUIRE: "문의",
  LINK: "같은 품목으로 연결",
  REJECT: "다른 품목으로 나눔",
};
const NAMES = Object.fromEntries([...LINE_FIELDS, ...TOTAL_FIELDS].map((f) => [f.key, f.name]));
const never = () => false;

/** 펼쳤을 때만 불러온다. version이 바뀌면 새로 불러온다. */
export function History({ id, version }: { id: number; version: number }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="mt-6" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer font-bold">처리 기록</summary>
      {open && <Entries key={version} id={id} />}
    </details>
  );
}

function Entries({ id }: { id: number }) {
  const { data, error } = useApi<HistoryEntry[]>(`/reconciliations/${id}/history`, never);
  if (error) return <p role="alert" className="notice mt-2">{error}</p>;
  if (!data) return <p role="status" className="mt-2">불러오는 중입니다</p>;
  if (data.length === 0) return <p className="mt-2 text-sub">아직 처리한 기록이 없습니다.</p>;
  return (
    <ol className="mt-2 border-t border-line text-[14px]">
      {data.map((entry, i) => {
        const line = entry.statement_line ?? entry.order_line;
        return (
          <li key={i} className="border-b border-line py-2">
            <span className="mr-3 text-sub">{formatTime(entry.created_at)}</span>
            <b className="font-semibold">{ACTIONS[entry.action]}</b> {line ? fullName(line) : "서류 합계"}
            {entry.changes.map((change) => (
              <span key={change.field} className="block text-sub">
                {NAMES[change.field] ?? change.field}: {value(change.before)} → {value(change.after)}
              </span>
            ))}
            {entry.reason && <span className="block text-sub">이유: {entry.reason}</span>}
          </li>
        );
      })}
    </ol>
  );
}

function value(text: string | null): string {
  return text === null ? "없음" : formatNumber(text);
}
