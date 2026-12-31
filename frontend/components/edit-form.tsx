"use client";

import { type FormEvent, useState } from "react";
import { errorText, send, type Values } from "@/lib/api";
import { current, type Field, show } from "@/lib/values";

/** 값을 고쳐 저장한다. AI가 읽은 값은 그대로 남는다. */
export function EditForm<F extends string>({
  fields,
  from,
  path,
  askReason = false,
  onDone,
  onCancel,
}: {
  fields: Field<F>[];
  from: Values<F>;
  path: string;
  askReason?: boolean;
  onDone: () => void | Promise<void>;
  onCancel: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const changes: Record<string, string | null> = {};
    for (const field of fields) {
      const typed = String(form.get(field.key) ?? "").trim();
      if (typed === current(from, field)) continue;
      // 비우거나 AI가 읽은 값과 같게 적으면 고친 값을 지운다
      const same = typed === "" || typed === show(from[field.key], field.number);
      changes[field.key] = same ? null : typed;
    }
    if (Object.keys(changes).length === 0) return onCancel();
    setBusy(true);
    try {
      const reason = String(form.get("reason") ?? "").trim();
      await send("PATCH", path, reason ? { ...changes, reason } : changes);
      await onDone();
    } catch (failure) {
      setError(errorText(failure));
      setBusy(false);
    }
  }

  return (
    <form
      onSubmit={save}
      onKeyDown={(event) => {
        if (event.key === "Escape") onCancel();
      }}
    >
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {fields.map((field, index) => (
          <label key={field.key} className="text-[12px] text-sub">
            {field.name}
            <input
              name={field.key}
              defaultValue={current(from, field)}
              inputMode={field.number ? "decimal" : undefined}
              autoFocus={index === 0}
              className={field.number ? "field num" : "field"}
            />
          </label>
        ))}
      </div>
      {askReason && (
        <label className="mt-2 block text-[12px] text-sub">
          이유 (선택)
          <input name="reason" maxLength={1000} className="field" />
        </label>
      )}
      <p className="my-2 text-[13px] text-sub">비워 두면 AI가 읽은 값으로 돌아갑니다.</p>
      {error && (
        <p role="alert" className="notice mb-2">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <button type="submit" className="btn-main" disabled={busy}>
          저장
        </button>
        <button type="button" className="btn" disabled={busy} onClick={onCancel}>
          취소
        </button>
      </div>
    </form>
  );
}
