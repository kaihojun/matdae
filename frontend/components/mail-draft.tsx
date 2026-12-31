"use client";

import { useRef, useState } from "react";

/** 문의 메일 초안. 고쳐서 복사할 수 있고, 보내지는 않는다. */
export function MailDraft({ subject, body }: { subject: string; body: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const text = useRef<HTMLTextAreaElement>(null);
  const [result, setResult] = useState("");

  async function copy() {
    if (!text.current) return;
    try {
      await navigator.clipboard.writeText(text.current.value);
      setResult("복사했습니다. 메일에 붙여 넣어 주세요.");
    } catch {
      text.current.select();
      setResult("자동으로 복사하지 못했습니다. 선택된 글을 직접 복사해 주세요.");
    }
  }

  return (
    <>
      <button
        type="button"
        className="btn"
        onClick={() => {
          setResult("");
          dialog.current?.showModal();
        }}
      >
        문의 메일 초안
      </button>
      <dialog
        ref={dialog}
        aria-labelledby="mail-title"
        className="m-auto w-[min(40rem,calc(100vw-2rem))] rounded-md border border-line bg-white p-5 text-ink backdrop:bg-black/40"
      >
        <h2 id="mail-title" className="text-lg font-bold">
          문의 메일 초안
        </h2>
        <p className="mb-3 text-[13px] text-sub">
          문의로 표시한 항목을 모았습니다. 메일은 보내지 않으니 복사해서 쓰세요.
        </p>
        <textarea
          // 문의한 항목이 바뀌면 새 초안으로 바꾼다
          key={subject + body}
          ref={text}
          aria-label="메일 내용"
          defaultValue={`제목: ${subject}\n\n${body}`}
          rows={16}
          className="field"
        />
        <p role="status" className="my-2 min-h-6 text-[13px]">
          {result}
        </p>
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={() => dialog.current?.close()}>
            닫기
          </button>
          <button type="button" className="btn-main" onClick={copy}>
            복사
          </button>
        </div>
      </dialog>
    </>
  );
}
