"use client";

import { type ReactNode, useState } from "react";
import {
  type DocumentDetail,
  type DocumentLine,
  type ResultLine,
  TYPE_NAMES,
} from "@/lib/api";
import { formatNumber } from "@/lib/format";
import { CHECKS, decision, decisionName, notes, unlinked } from "@/lib/results";
import { current, fullName, LINE_FIELDS, show, TOTAL_FIELDS } from "@/lib/values";
import { EditForm } from "./edit-form";

export type Editing = "order" | "statement" | "totals" | null;
export type Act = "APPROVE" | "INQUIRE" | "LINK" | "REJECT";

type Props = {
  line: ResultLine;
  all: ResultLine[];
  order: DocumentDetail | null;
  statement: DocumentDetail | null;
  open: boolean;
  locked: boolean;
  busy: boolean;
  editing: Editing;
  onToggle: () => void;
  onEdit: (editing: Editing) => void;
  onEdited: () => Promise<void>;
  onAct: (action: Act, reason: string) => void;
  onLink: (orderLine: number, statementLine: number) => void;
};

const NUMBER_CELLS = LINE_FIELDS.filter((field) => field.number || field.key === "unit");

export function ResultItem(props: Props) {
  const { line, open, onToggle } = props;
  const reasons = notes(line);
  const [title, subtitle] = headline(line, props.statement);
  return (
    <li className={`border-t border-line last:border-b ${open ? "bg-[#fafbfc]" : ""}`}>
      <button
        type="button"
        data-row
        aria-expanded={open}
        onClick={onToggle}
        className={`grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 px-2 py-2.5 text-left sm:grid-cols-[minmax(0,1fr)_9.5rem_9.5rem] ${open ? "bg-brand-soft" : "hover:bg-soft"}`}
      >
        <span>
          <b className="block font-semibold">{title}</b>
          <small className="text-[13px] text-sub">{subtitle}</small>
        </span>
        <span className="num row-start-2 text-[14px] sm:row-start-1 sm:col-start-2">
          <Difference line={line} />
        </span>
        <span className="col-start-2 row-start-1 flex flex-col items-end gap-1 sm:col-start-3">
          {reasons.length === 0 ? (
            <span className="px-2 text-[13px] text-ok">일치</span>
          ) : line.needs_action ? (
            reasons.map((reason) => (
              <span
                key={reason}
                className="rounded border border-warn-line bg-warn-soft px-2 text-[13px] whitespace-nowrap text-warn"
              >
                {reason}
              </span>
            ))
          ) : (
            <span className="rounded border border-line bg-soft px-2 text-[13px] text-sub">
              {decisionName(line)}
            </span>
          )}
        </span>
      </button>
      {open && <Detail {...props} />}
    </li>
  );
}

function headline(line: ResultLine, statement: DocumentDetail | null): [string, string] {
  const { order_line: a, statement_line: b } = line;
  if (line.kind === "DOCUMENT") {
    const paper = line.document_id === statement?.id ? "거래명세서" : "발주서";
    if (!line.amount_check) return [`${paper} 합계`, "값이 비어 있어 계산을 확인하지 못했습니다"];
    return [`${paper} 합계`, `${CHECKS[line.amount_check]} 다릅니다`];
  }
  if (a && b) return [fullName(a), `명세서: ${fullName(b)}`];
  if (a) return [fullName(a), "명세서에서 찾지 못했습니다"];
  return b ? [fullName(b), "발주서에서 찾지 못했습니다"] : ["", ""];
}

function Difference({ line }: { line: ResultLine }) {
  const { order_line: a, statement_line: b } = line;
  if (line.kind === "DOCUMENT" && line.expected !== null && line.actual !== null) {
    return (
      <>
        {formatNumber(line.expected)} → <b className="text-warn">{formatNumber(line.actual)}</b>
      </>
    );
  }
  if (line.kind !== "RESULT" || !a || !b) return null;
  return NUMBER_CELLS.filter((field) => differs(line, field.key)).map((field) => (
    <span key={field.key} className="block">
      {field.name} {current(a, field) || "없음"} →{" "}
      <b className="text-warn">{current(b, field) || "없음"}</b>
    </span>
  ));
}

function differs(line: ResultLine, key: string): boolean {
  if (key === "quantity") return line.quantity_diff !== null;
  if (key === "unit_price") return line.unit_price_diff !== null;
  return key === "unit" && line.codes.includes("UNIT_CHECK");
}

function Detail(props: Props) {
  const { line, order, statement, locked, busy, editing, onEdit, onEdited, onAct } = props;
  const [picking, setPicking] = useState(false);
  const [reason, setReason] = useState("");
  const { order_line: a, statement_line: b } = line;
  const document = line.kind === "DOCUMENT" ? (line.document_id === order?.id ? order : statement) : null;
  const target = editing === "order" ? a : editing === "statement" ? b : null;
  const asks = notes(line).length > 0 && line.kind !== "CANDIDATE";
  const reviewed = line.reviews.filter((review) => review.reason).at(-1)?.reason;

  return (
    <div className="px-2 pt-1 pb-4">
      {document ? (
        <Totals document={document} line={line} />
      ) : (
        <Lines line={line} locked={locked} busy={busy} onEdit={onEdit} />
      )}
      {line.linked_by === "MANUAL" && (
        <p className="mb-2 text-[13px] text-sub">담당자가 직접 연결한 품목입니다.</p>
      )}
      {reviewed && <p className="mb-2 text-[13px] text-sub">남긴 이유: {reviewed}</p>}
      {locked ? null : target ? (
        <>
          <p className="mb-2 font-semibold">{editing === "order" ? "발주서" : "거래명세서"} 값 고치기</p>
          <EditForm
            key={target.id}
            fields={LINE_FIELDS}
            from={target}
            path={`/document-lines/${target.id}`}
            askReason
            onDone={onEdited}
            onCancel={() => onEdit(null)}
          />
        </>
      ) : document && editing === "totals" ? (
        <EditForm
          fields={TOTAL_FIELDS}
          from={document}
          path={`/documents/${document.id}`}
          askReason
          onDone={onEdited}
          onCancel={() => onEdit(null)}
        />
      ) : picking ? (
        <Picker {...props} onCancel={() => setPicking(false)} />
      ) : (
        <>
          {asks && (
            <label className="mb-3 block text-[13px] text-sub">
              이유 (선택)
              <input
                value={reason}
                maxLength={1000}
                onChange={(event) => setReason(event.target.value)}
                placeholder="예: 단가 인상 합의함"
                className="field"
              />
            </label>
          )}
          <div className="flex flex-wrap gap-2">
            {asks && (
              <>
                <button type="button" className="btn-main" disabled={busy} onClick={() => onAct("APPROVE", reason)}>
                  이대로 승인 <Key>A</Key>
                </button>
                <button type="button" className="btn" disabled={busy} onClick={() => onAct("INQUIRE", reason)}>
                  거래처에 문의 <Key>Q</Key>
                </button>
              </>
            )}
            {line.kind === "CANDIDATE" && (
              <>
                <button type="button" className="btn-main" disabled={busy} onClick={() => onAct("LINK", "")}>
                  같은 품목
                </button>
                <button type="button" className="btn" disabled={busy} onClick={() => onAct("REJECT", "")}>
                  다른 품목
                </button>
              </>
            )}
            {document && (
              <button type="button" className="btn" disabled={busy} onClick={() => onEdit("totals")}>
                값 고치기 <Key>E</Key>
              </button>
            )}
            {line.kind === "RESULT" && a && b && (
              <button type="button" className="btn ml-auto" disabled={busy} onClick={() => onAct("REJECT", "")}>
                다른 품목임
              </button>
            )}
            {line.kind === "RESULT" && !(a && b) && (
              <button type="button" className="btn ml-auto" disabled={busy} onClick={() => setPicking(true)}>
                직접 연결
              </button>
            )}
          </div>
          {decision(line) && <p className="mt-2 text-[13px] text-sub">다시 누르면 결정을 바꿀 수 있습니다.</p>}
        </>
      )}
    </div>
  );
}

function Key({ children }: { children: ReactNode }) {
  return (
    <kbd aria-hidden className="ml-1 rounded-[3px] border border-current px-1 font-sans text-[12px] opacity-65">
      {children}
    </kbd>
  );
}

function Lines({
  line,
  locked,
  busy,
  onEdit,
}: {
  line: ResultLine;
  locked: boolean;
  busy: boolean;
  onEdit: (editing: Editing) => void;
}) {
  const rows: ["order" | "statement", string, DocumentLine | null][] = [
    ["order", "발주서", line.order_line],
    ["statement", "명세서", line.statement_line],
  ];
  const byKey = line.statement_line ? "statement" : "order"; // E를 누르면 고치는 쪽
  return (
    <div className="overflow-x-auto">
      <table className="my-2 w-full text-[14px]">
        <thead className="text-[13px] text-sub">
          <tr>
            <td />
            <th className="px-2 py-1 text-left font-normal">품목</th>
            {NUMBER_CELLS.map((field) => (
              <th key={field.key} className={`px-2 py-1 font-normal ${field.number ? "num" : "text-left"}`}>
                {field.name}
              </th>
            ))}
            <td />
          </tr>
        </thead>
        <tbody>
          {rows.map(([side, paper, item]) => {
            if (!item) return null;
            const was = [item.item_name, item.spec].filter(Boolean).join(" ") || "없음";
            const renamed = item.corrected_item_name !== null || item.corrected_spec !== null;
            return (
              <tr key={side} className="border-t border-line">
                <th className="px-2 py-1.5 text-left font-normal whitespace-nowrap text-sub">{paper}</th>
                <td className="min-w-32 px-2 py-1.5">
                  {fullName(item)}
                  {renamed && <small className="block text-sub">AI가 읽은 값 {was}</small>}
                </td>
                {NUMBER_CELLS.map((field) => (
                  <td
                    key={field.key}
                    className={`px-2 py-1.5 ${field.number ? "num" : ""} ${differs(line, field.key) ? "bg-warn-soft font-bold" : ""}`}
                  >
                    {current(item, field) || "-"}
                    {item[`corrected_${field.key}`] !== null && (
                      <small className="block font-normal text-sub">
                        AI가 읽은 값 {show(item[field.key], field.number) || "없음"}
                      </small>
                    )}
                  </td>
                ))}
                <td className="py-1.5 pl-2 text-right">
                  {!locked && (
                    <button
                      type="button"
                      className="btn px-2 py-0.5 text-[13px]"
                      disabled={busy}
                      aria-label={`${paper} 값 고치기`}
                      onClick={() => onEdit(side)}
                    >
                      고치기 {side === byKey && <Key>E</Key>}
                    </button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Totals({ document, line }: { document: DocumentDetail; line: ResultLine }) {
  return (
    <>
      <p className="my-2">
        {line.amount_check && line.expected !== null && line.actual !== null ? (
          <>
            계산한 값은 <b>{formatNumber(line.expected)}</b>인데 {TYPE_NAMES[document.doc_type]}에 적힌 값은{" "}
            <b>{formatNumber(line.actual)}</b>입니다. 원본을 확인해 주세요.
          </>
        ) : (
          "비어 있는 값이 있어 계산을 확인하지 못했습니다. 원본을 확인해 주세요."
        )}
      </p>
      <dl className="mb-3 flex flex-wrap gap-x-6">
        {TOTAL_FIELDS.map((field) => (
          <div key={field.key}>
            <dt className="text-[13px] text-sub">{field.name}</dt>
            <dd className="tabular-nums">
              {current(document, field) || "-"}
              {document[`corrected_${field.key}`] !== null && (
                <small className="block text-sub">
                  AI가 읽은 값 {show(document[field.key], true) || "없음"}
                </small>
              )}
            </dd>
          </div>
        ))}
      </dl>
    </>
  );
}

function Picker({ line, all, order, statement, busy, onLink, onCancel }: Props & { onCancel: () => void }) {
  const { order_line: a, statement_line: b } = line;
  const other = a ? statement : order;
  const choices = unlinked(other?.lines ?? [], all, a ? "statement" : "order");
  return (
    <>
      <p className="mb-2">
        {choices.length
          ? `${a ? "거래명세서" : "발주서"}에서 남은 품목 중 같은 것을 고르세요.`
          : `${a ? "거래명세서" : "발주서"}에 남은 품목이 없습니다.`}
      </p>
      <div className="flex flex-wrap gap-2">
        {choices.map((choice, i) => (
          <button
            key={choice.id}
            type="button"
            className="btn whitespace-normal"
            autoFocus={i === 0}
            disabled={busy}
            onClick={() => onLink(a?.id ?? choice.id, b?.id ?? choice.id)}
          >
            {fullName(choice)}
          </button>
        ))}
        <button type="button" className="btn ml-auto" onClick={onCancel}>
          취소
        </button>
      </div>
    </>
  );
}
