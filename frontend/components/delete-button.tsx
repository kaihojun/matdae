"use client";

import { useId, useRef, useState } from "react";
import { errorText, send } from "@/lib/api";

/** 한 번 더 물어보고 삭제한다. 되돌릴 수 없다. */
export function DeleteButton({
  path,
  name,
  title,
  children,
  onDeleted,
}: {
  path: string;
  /** 무엇을 지우는 버튼인지 화면 낭독기에 알려줄 이름. */
  name: string;
  title: string;
  children: React.ReactNode;
  onDeleted: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const id = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await send("DELETE", path);
      dialog.current?.close();
      onDeleted();
    } catch (reason) {
      setError(errorText(reason));
    }
    setBusy(false);
  }

  return (
    <>
      <button
        type="button"
        className="btn text-danger"
        aria-label={`${name} 삭제`}
        onClick={() => {
          setError(null);
          dialog.current?.showModal();
        }}
      >
        삭제
      </button>
      <dialog
        ref={dialog}
        aria-labelledby={id}
        className="m-auto w-[min(28rem,calc(100vw-2rem))] rounded-md border border-line bg-white p-5 text-left font-normal whitespace-normal text-ink backdrop:bg-black/40"
      >
        <h2 id={id} className="text-lg font-bold">
          {title}
        </h2>
        <div className="mt-2 mb-4 break-words">{children}</div>
        {error && (
          <p role="alert" className="notice mb-4">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={() => dialog.current?.close()}>
            취소
          </button>
          <button type="button" className="btn-danger" disabled={busy} onClick={remove}>
            삭제하기
          </button>
        </div>
      </dialog>
    </>
  );
}
