"use client";

import { type ReactNode, useState } from "react";
import type { DocumentDetail, Values } from "@/lib/api";
import { current, type Field, LINE_FIELDS, show, TOTAL_FIELDS } from "@/lib/values";
import { EditForm } from "./edit-form";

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
      <dl className="mb-5 grid grid-cols-[auto_1fr] border-t border-l border-line">
        {info.map(([name, value]) => (
          <div key={name} className="contents">
            <dt className="border-r border-b border-line bg-brand-soft px-3 py-1.5 font-semibold text-brand-dark">
              {name}
            </dt>
            <dd
              className={`border-r border-b border-line px-3 py-1.5 break-all ${value ? "" : "text-sub"}`}
            >
              {value ?? "읽지 못함"}
            </dd>
          </div>
        ))}
      </dl>
      <h3 className="mb-2 font-bold">품목 {document.lines.length}개</h3>
      <Sheet fields={LINE_FIELDS}>
        {document.lines.map((line) => (
          <Row
            key={line.id}
            fields={LINE_FIELDS}
            from={line}
            path={`/document-lines/${line.id}`}
            label={`${line.position}번째 품목 고치기`}
            editing={editing === line.id}
            focus={closed === line.id}
            onEdit={() => setEditing(line.id)}
            onDone={done}
            onCancel={close}
          />
        ))}
      </Sheet>
      <h3 className="mt-5 mb-2 font-bold">서류 합계</h3>
      <Sheet fields={TOTAL_FIELDS}>
        <Row
          fields={TOTAL_FIELDS}
          from={document}
          path={`/documents/${document.id}`}
          label="서류 합계 고치기"
          editing={editing === "totals"}
          focus={closed === "totals"}
          onEdit={() => setEditing("totals")}
          onDone={done}
          onCancel={close}
        />
      </Sheet>
    </>
  );
}

function Sheet<F extends string>({ fields, children }: { fields: Field<F>[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="sheet [&_td]:px-2 [&_th]:px-2">
        <thead>
          <tr>
            {fields.map((field) => (
              <th key={field.key} className={field.number ? "num" : "text-left whitespace-nowrap"}>
                {field.name}
              </th>
            ))}
            <th />
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

function Row<F extends string>({
  fields,
  from,
  path,
  label,
  editing,
  focus,
  onEdit,
  onDone,
  onCancel,
}: {
  fields: Field<F>[];
  from: Values<F>;
  path: string;
  label: string;
  editing: boolean;
  focus: boolean;
  onEdit: () => void;
  onDone: () => void;
  onCancel: () => void;
}) {
  if (editing) {
    return (
      <tr>
        <td colSpan={fields.length + 1} className="bg-soft">
          <EditForm fields={fields} from={from} path={path} onDone={onDone} onCancel={onCancel} />
        </td>
      </tr>
    );
  }
  return (
    <tr>
      {fields.map((field, index) => (
        <td
          key={field.key}
          className={field.number ? "num" : index === 0 ? "min-w-28 font-semibold" : ""}
        >
          {current(from, field) || <span className="text-sub">-</span>}
          {from[`corrected_${field.key}`] !== null && (
            <small className="block font-normal text-warn">
              AI가 읽은 값 {show(from[field.key], field.number) || "없음"}
            </small>
          )}
        </td>
      ))}
      <td className="w-px text-right">
        <button
          type="button"
          className="btn px-2 py-0.5 text-[13px]"
          aria-label={label}
          autoFocus={focus}
          onClick={onEdit}
        >
          고치기
        </button>
      </td>
    </tr>
  );
}
