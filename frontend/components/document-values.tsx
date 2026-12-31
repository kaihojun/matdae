"use client";

import { useState } from "react";
import type { DocumentDetail, Values } from "@/lib/api";
import { current, type Field, LINE_FIELDS, show, TOTAL_FIELDS } from "@/lib/values";
import { EditForm } from "./edit-form";

const LINE_GRID =
  "grid-cols-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,1.2fr)_minmax(0,1fr)_2.5rem_minmax(0,1fr)_minmax(0,1.2fr)]";

/** AI가 읽은 값을 보여주고 고친다. 고친 값은 AI가 읽은 값과 따로 저장된다. */
export function DocumentValues({
  document,
  onChanged,
}: {
  document: DocumentDetail;
  onChanged: () => void;
}) {
  const [editing, setEditing] = useState<number | "totals" | null>(null);
  // 닫은 뒤 키보드 초점을 그 자리의 고치기 버튼으로 돌려준다
  const [closed, setClosed] = useState<number | "totals" | null>(null);
  const close = () => {
    setClosed(editing);
    setEditing(null);
  };
  const done = () => {
    close();
    onChanged();
  };
  const info = [
    ["문서번호", document.document_no],
    ["발주번호", document.order_no],
    ["날짜", document.document_date],
    ["공급자", document.supplier],
    ["받는 곳", document.buyer],
  ];
  return (
    <>
      <dl className="mb-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        {info.map(([name, value]) => (
          <div key={name} className="contents">
            <dt className="text-sub">{name}</dt>
            <dd className={value ? "" : "text-sub"}>{value ?? "읽지 못함"}</dd>
          </div>
        ))}
      </dl>
      <h3 className="mb-1 font-bold">품목 {document.lines.length}</h3>
      <ul className="border-t border-line">
        {document.lines.map((line) => (
          <li key={line.id} className="border-b border-line py-2">
            {editing === line.id ? (
              <EditForm
                fields={LINE_FIELDS}
                from={line}
                path={`/document-lines/${line.id}`}
                onDone={done}
                onCancel={close}
              />
            ) : (
              <Shown
                fields={LINE_FIELDS}
                from={line}
                grid={LINE_GRID}
                focus={closed === line.id}
                label={`${line.position}번째 품목 고치기`}
                onEdit={() => setEditing(line.id)}
              />
            )}
          </li>
        ))}
      </ul>
      <h3 className="mt-4 mb-1 font-bold">서류 합계</h3>
      {editing === "totals" ? (
        <EditForm
          fields={TOTAL_FIELDS}
          from={document}
          path={`/documents/${document.id}`}
          onDone={done}
          onCancel={close}
        />
      ) : (
        <Shown
          fields={TOTAL_FIELDS}
          from={document}
          grid="grid-cols-3"
          focus={closed === "totals"}
          label="서류 합계 고치기"
          onEdit={() => setEditing("totals")}
        />
      )}
    </>
  );
}

function Shown<F extends string>({
  fields,
  from,
  grid,
  focus,
  label,
  onEdit,
}: {
  fields: Field<F>[];
  from: Values<F>;
  grid: string;
  focus: boolean;
  label: string;
  onEdit: () => void;
}) {
  return (
    <div className="flex items-start justify-between gap-3">
      <dl className={`grid flex-1 gap-x-3 gap-y-1 ${grid}`}>
        {fields.map((field) => {
          const corrected = from[`corrected_${field.key}`] !== null;
          const value = current(from, field);
          return (
            <div key={field.key} className={field.number ? "sm:text-right" : ""}>
              <dt className="text-[12px] text-sub">{field.name}</dt>
              <dd className={field.number ? "tabular-nums" : "break-all"}>
                {value || <span className="text-sub">-</span>}
                {corrected && (
                  <small className="block text-warn">
                    AI가 읽은 값 {show(from[field.key], field.number) || "없음"}
                  </small>
                )}
              </dd>
            </div>
          );
        })}
      </dl>
      <button
        type="button"
        className="btn text-[13px]"
        aria-label={label}
        autoFocus={focus}
        onClick={onEdit}
      >
        고치기
      </button>
    </div>
  );
}
