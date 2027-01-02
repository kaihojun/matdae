"use client";

import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  api,
  type DocumentDetail,
  errorText,
  type ReconciliationDetail,
  type ResultLine,
  send,
} from "@/lib/api";
import { draftMail } from "@/lib/mail";
import { group, keyOf, notes } from "@/lib/results";
import { useApi } from "@/lib/use-api";
import { current, TOTAL_FIELDS } from "@/lib/values";
import { History } from "./history";
import { MailDraft } from "./mail-draft";
import { type Act, type Editing, ResultItem } from "./result-item";
import { SourceSheet } from "./source-sheet";

const comparing = (found: ReconciliationDetail) => found.status === "PROCESSING";
const never = () => false;
const SAID: Record<Act, string> = {
  APPROVE: "승인했습니다",
  INQUIRE: "문의로 표시했습니다",
  LINK: "같은 품목으로 연결했습니다",
  REJECT: "다른 품목으로 나눴습니다",
};

type View = "both" | "order" | "statement";
const VIEWS: [View, string][] = [
  ["both", "함께 보기"],
  ["order", "발주서"],
  ["statement", "거래명세서"],
];

type Tone = { box: string; head: string };
const TODO: Tone = { box: "border-warn-line", head: "border-warn-line bg-warn-soft text-warn" };
const HANDLED: Tone = { box: "border-line", head: "border-[#b8c2cc] bg-soft text-ink" };
const SAME: Tone = { box: "border-line", head: "border-brand bg-brand-soft text-brand-dark" };

export function ReconciliationView({ id }: { id: number }) {
  const path = `/reconciliations/${id}`;
  const result = useApi<ReconciliationDetail>(path, comparing);
  const found = result.data;
  const order = useApi<DocumentDetail>(found ? `/documents/${found.order.id}` : null, never);
  const statement = useApi<DocumentDetail>(
    found?.statement ? `/documents/${found.statement.id}` : null,
    never,
  );
  const [chosen, setChosen] = useState<string | null | undefined>(undefined);
  const [editing, setEditing] = useState<Editing>(null);
  const [view, setView] = useState<View>("both");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const [version, setVersion] = useState(0);
  const refocus = useRef(false);
  const panel = useRef<HTMLDivElement>(null);
  const completeButton = useRef<HTMLButtonElement>(null);

  const groups = group(found?.lines ?? []);
  const shown = [...groups.todo, ...groups.handled, ...groups.same];
  const locked = found?.status === "COMPLETED";
  // 고르지 않았으면 먼저 확인할 항목을 연다
  const openKey = chosen === undefined ? (groups.todo[0] ? keyOf(groups.todo[0]) : null) : chosen;
  const selected = shown.find((line) => keyOf(line) === openKey) ?? null;

  // 처리한 뒤 키보드 초점을 다음 항목으로 옮긴다. 남은 것이 없으면 완료 버튼으로 간다.
  // useEffect는 늦게 실행되어, 새 항목이 그려지기 전에 지난 화면의 항목으로 초점을 옮길 수 있다
  useLayoutEffect(() => {
    if (!refocus.current || busy) return;
    refocus.current = false;
    const row = panel.current?.querySelector<HTMLElement>('[data-row][aria-expanded="true"]');
    (row ?? completeButton.current)?.focus();
  });

  useEffect(() => {
    if (!said) return;
    const timer = setTimeout(() => setSaid(""), 3000);
    return () => clearTimeout(timer);
  }, [said]);

  function open(key: string | null | undefined) {
    setChosen(key);
    setEditing(null);
    setError(null);
    refocus.current = true;
  }

  async function run(work: () => Promise<ReconciliationDetail>, message: string) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      result.update(await work());
      setVersion((n) => n + 1);
      setSaid(message);
      open(undefined);
    } catch (reason) {
      setError(errorText(reason));
    }
    setBusy(false);
  }

  const act = (line: ResultLine, action: Act, reason: string) =>
    run(
      () =>
        send("POST", `/reconciliation-lines/${line.id}/reviews`, {
          action,
          reason: reason.trim() || null,
        }),
      SAID[action],
    );

  const link = (orderLine: number, statementLine: number) =>
    run(
      () =>
        send("POST", `${path}/links`, {
          order_line_id: orderLine,
          statement_line_id: statementLine,
        }),
      "두 품목을 연결했습니다",
    );

  async function edited() {
    const key = openKey;
    result.update(await api<ReconciliationDetail>(path));
    order.reload();
    statement.reload();
    setVersion((n) => n + 1);
    setSaid("고친 값으로 다시 비교했습니다");
    open(key);
  }

  function complete() {
    if (!found || locked) return;
    if (found.remaining > 0) {
      setSaid(`처리하지 않은 항목이 ${found.remaining}개 있습니다`);
      open(undefined);
      return;
    }
    void run(() => send("POST", `${path}/complete`), "확인을 마쳤습니다");
  }

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement;
      if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      if (target.closest("input, textarea, select, dialog") || editing) return;
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        if (target.closest('[aria-label$="스크롤"]') || shown.length === 0) return;
        event.preventDefault();
        const at = shown.findIndex((line) => keyOf(line) === openKey);
        const to = at < 0 ? 0 : at + (event.key === "ArrowDown" ? 1 : -1);
        if (shown[to]) open(keyOf(shown[to]));
        return;
      }
      // 누르고 있어서 다음 항목까지 처리되는 일을 막는다
      if (event.repeat || busy || locked || !selected) return;
      const asks = notes(selected).length > 0 && selected.kind !== "CANDIDATE";
      const typed = panel.current?.querySelector<HTMLInputElement>("input")?.value ?? "";
      // 한글 입력 상태에서도 되도록 글자가 아니라 자판의 위치를 본다
      if (event.code === "KeyA" && asks) void act(selected, "APPROVE", typed);
      else if (event.code === "KeyQ" && asks) void act(selected, "INQUIRE", typed);
      else if (event.code === "KeyE") {
        setEditing(
          selected.kind === "DOCUMENT" ? "totals" : selected.statement_line ? "statement" : "order",
        );
      } else return;
      event.preventDefault();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (!found) {
    return (
      <div className="page">
        {result.error ? (
          <div role="alert" className="notice">
            <p className="mb-2">{result.error}</p>
            <button type="button" className="btn mr-2 text-ink" onClick={result.reload}>
              다시 불러오기
            </button>
            <Link href="/" className="btn text-ink">
              목록으로
            </Link>
          </div>
        ) : (
          <p role="status">불러오는 중입니다</p>
        )}
      </div>
    );
  }

  const mail = draftMail(found);
  const ready = ["NEEDS_REVIEW", "MATCHED", "COMPLETED"].includes(found.status);
  const papers = [
    ["order", order.data ?? found.order, selected?.order_line ?? null] as const,
    ...(found.statement
      ? [["statement", statement.data ?? found.statement, selected?.statement_line ?? null] as const]
      : []),
  ];
  const list = (title: string, help: string, lines: ResultLine[], tone: Tone) =>
    lines.length > 0 && (
      <section className={`mt-5 border bg-white ${tone.box}`}>
        <div
          className={`flex flex-wrap items-baseline gap-x-3 border-b-2 px-4 py-2.5 ${tone.head}`}
        >
          <h2 className="text-xl font-bold">
            {title} {lines.length}개
          </h2>
          <p className="text-[13px]">{help}</p>
        </div>
        <ul className="space-y-3 p-3">
          {lines.map((line) => {
            const key = keyOf(line);
            return (
              <ResultItem
                key={key}
                line={line}
                all={found.lines}
                order={order.data}
                statement={statement.data}
                open={key === openKey}
                locked={locked}
                busy={busy}
                editing={key === openKey ? editing : null}
                onToggle={() => open(key === openKey ? null : key)}
                onEdit={(next) => {
                  setEditing(next);
                  if (next === null) refocus.current = true;
                }}
                onEdited={edited}
                onAct={(action, reason) => void act(line, action, reason)}
                onLink={(a, b) => void link(a, b)}
              />
            );
          })}
        </ul>
      </section>
    );

  return (
    <div className="flex min-h-0 flex-1 flex-col lg:h-[calc(100dvh-53px)] lg:flex-none">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-line bg-white px-5 py-3">
        <div className="min-w-48 flex-1">
          <h1 className="text-[19px] leading-snug font-bold">
            {found.order.supplier ?? found.statement?.supplier ?? "거래처 없음"}
          </h1>
          <p className="text-[13px] text-sub">발주번호 {found.order.order_no ?? "없음"}</p>
        </div>
        {ready && (
          <>
            <p data-testid="remaining" className="text-right font-bold">
              {locked
                ? "확인 완료"
                : found.remaining
                  ? `확인할 항목 ${found.remaining}개`
                  : "모두 확인했습니다"}
            </p>
            {mail && <MailDraft {...mail} />}
            <a href={`/api${path}/export`} className="btn">
              Excel 받기
            </a>
            <button
              ref={completeButton}
              type="button"
              // 남은 항목이 있어도 누를 수 있고, 누르면 남은 개수를 알려준다
              className={found.remaining > 0 ? "btn" : "btn-main"}
              disabled={locked || busy}
              onClick={complete}
            >
              확인 완료
            </button>
          </>
        )}
      </div>
      <div className="grid min-h-0 flex-1 lg:grid-cols-[minmax(0,46fr)_minmax(0,54fr)]">
        <div className="flex h-[60dvh] min-h-0 flex-col bg-[#dfe4e9] lg:h-auto">
          <div className="flex gap-1 px-4 py-2.5">
            {VIEWS.map(([key, name]) => (
              <button
                key={key}
                type="button"
                aria-pressed={view === key}
                onClick={() => setView(key)}
                className={`rounded px-3 py-1 ${view === key ? "bg-white font-bold" : "text-[#3d4855]"}`}
              >
                {name}
              </button>
            ))}
          </div>
          <div className="flex min-h-0 flex-1 flex-col gap-2.5 px-4 pb-4">
            {papers
              .filter(([key]) => view === "both" || view === key)
              .map(([key, document, line]) => (
                <SourceSheet
                  key={key}
                  document={document}
                  line={line}
                  missing={selected !== null && selected.kind !== "DOCUMENT"}
                />
              ))}
          </div>
        </div>
        <div ref={panel} className="min-h-0 overflow-auto bg-soft px-5 pb-8">
          {(error ?? result.error ?? order.error ?? statement.error) && (
            <p role="alert" className="notice mt-4">
              {error ?? result.error ?? order.error ?? statement.error}
            </p>
          )}
          {found.status === "PROCESSING" && (
            <p role="status" className="mt-5">
              두 서류를 비교하는 중입니다
            </p>
          )}
          {found.status === "WAITING" && (
            <p className="mt-5">
              거래명세서를 기다리고 있습니다.{" "}
              <Link href={`/upload?order=${found.order.id}`} className="text-brand underline">
                거래명세서 올리기
              </Link>
            </p>
          )}
          {found.status === "FAILED" && (
            <div role="alert" className="notice mt-4">
              <p className="mb-2">{found.error ?? "서류를 비교하지 못했습니다"}</p>
              <button
                type="button"
                className="btn text-ink"
                disabled={busy}
                onClick={() => run(() => send("POST", `${path}/retry`), "").then(result.reload)}
              >
                다시 비교
              </button>
            </div>
          )}
          {ready && !locked && found.embedding_error && (
            <p className="notice mt-4 text-[14px]">
              표기가 많이 다른 품목은 잇지 못했을 수 있습니다. {found.embedding_error}
            </p>
          )}
          {ready && (
            <>
              {list("확인할 항목", "원본과 비교해서 하나씩 정해 주세요", groups.todo, TODO)}
              {list("처리한 항목", "", groups.handled, HANDLED)}
              {list("일치", "확인하지 않아도 됩니다", groups.same, SAME)}
              <Sums order={order.data} statement={statement.data} />
              <History id={id} version={version} />
              {!locked && (
                <p className="mt-6 text-[13px] text-sub">
                  키보드: ↑ ↓ 항목 이동, Enter 펼치기, A 승인, Q 문의, E 값 고치기
                </p>
              )}
            </>
          )}
        </div>
      </div>
      <p
        role="status"
        className={
          said
            ? "fixed bottom-6 left-1/2 z-10 -translate-x-1/2 rounded-md bg-ink px-4 py-2.5 text-white"
            : "sr-only"
        }
      >
        {said}
      </p>
    </div>
  );
}

function Sums({
  order,
  statement,
}: {
  order: DocumentDetail | null;
  statement: DocumentDetail | null;
}) {
  return (
    <section className="mt-5 border border-line bg-white px-4 pt-3 pb-4">
      <h2 className="mb-2 text-xl font-bold">서류 합계</h2>
      <table className="sheet">
        <thead>
          <tr>
            <th />
            {TOTAL_FIELDS.map((field) => (
              <th key={field.key} className="num">
                {field.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {(
            [
              ["발주서", order],
              ["명세서", statement],
            ] as const
          ).map(([name, document]) => (
            <tr key={name}>
              <th className="text-left whitespace-nowrap">{name}</th>
              {TOTAL_FIELDS.map((field) => (
                <td key={field.key} className="num">
                  {(document && current(document, field)) || "-"}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
