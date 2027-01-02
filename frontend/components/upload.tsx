"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  type DocType,
  type DocumentDetail,
  enter,
  errorText,
  send,
  sizeProblem,
  TYPE_NAMES,
  uploadDocument,
} from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { DocumentValues } from "./document-values";

const SAMPLES = "https://github.com/kaihojun/matdae/tree/main/samples/check/baseline";
const never = () => false;
const reading = (document: DocumentDetail) => document.status === "PROCESSING";
const path = (id: number | null) => (id === null ? null : `/documents/${id}`);

type Ids = { order: number | null; statement: number | null };
type Slot = keyof Ids;
const TYPES: Record<Slot, DocType> = { order: "purchase_order", statement: "delivery_statement" };
const SLOTS: Slot[] = ["order", "statement"];

function address(ids: Ids): string {
  const query = SLOTS.flatMap((slot) => (ids[slot] === null ? [] : [`${slot}=${ids[slot]}`]));
  return query.length ? `/upload?${query.join("&")}` : "/upload";
}

/** 올린 서류의 번호를 주소에 두어 새로 고쳐도 이어서 볼 수 있다. */
export function Upload({
  orderId,
  statementId,
}: {
  orderId: number | null;
  statementId: number | null;
}) {
  const router = useRouter();
  const ids: Ids = { order: orderId, statement: statementId };
  const health = useApi<{ ai_mode: string }>("/health", never);
  const loaded = {
    order: useApi<DocumentDetail>(path(orderId), reading),
    statement: useApi<DocumentDetail>(path(statementId), reading),
  };
  const [files, setFiles] = useState<Record<Slot, File | null>>({ order: null, statement: null });
  const [errors, setErrors] = useState<Record<Slot | "all", string | null>>({
    order: null,
    statement: null,
    all: null,
  });
  const [busy, setBusy] = useState(false);

  const chosen = SLOTS.filter((slot) => ids[slot] === null && files[slot]);
  const ready = (slot: Slot) => loaded[slot].data?.status === "EXTRACTED";

  function choose(slot: Slot, file: File | null) {
    const problem = file && sizeProblem(file);
    setFiles((old) => ({ ...old, [slot]: problem ? null : file }));
    setErrors((old) => ({ ...old, [slot]: problem && `${file.name}: ${problem}` }));
  }

  async function read() {
    setBusy(true);
    setErrors((old) => ({ ...old, all: null }));
    try {
      await enter();
    } catch (error) {
      setErrors((old) => ({ ...old, all: errorText(error) }));
      setBusy(false);
      return;
    }
    const next = { ...ids };
    await Promise.all(
      chosen.map(async (slot) => {
        try {
          next[slot] = (await uploadDocument(TYPES[slot], files[slot]!)).id;
          choose(slot, null);
        } catch (error) {
          setErrors((old) => ({ ...old, [slot]: errorText(error) }));
        }
      }),
    );
    router.replace(address(next));
    setBusy(false);
  }

  async function readAgain(slot: Slot) {
    setErrors((old) => ({ ...old, [slot]: null }));
    try {
      await send("POST", `/documents/${ids[slot]}/retry`);
    } catch (error) {
      setErrors((old) => ({ ...old, [slot]: errorText(error) }));
    }
    loaded[slot].reload();
  }

  async function compare() {
    setBusy(true);
    setErrors((old) => ({ ...old, all: null }));
    try {
      const { id } = await send<{ id: number }>("POST", "/reconciliations", {
        order_id: orderId,
        statement_id: statementId,
      });
      router.push(statementId === null ? "/" : `/reconciliations/${id}`);
    } catch (error) {
      setErrors((old) => ({ ...old, all: errorText(error) }));
      setBusy(false);
    }
  }

  return (
    <>
      <h1 className="text-xl font-bold">서류 올리기</h1>
      <p className="mb-4 text-sub">
        PDF, JPG, PNG를 올릴 수 있습니다. PDF는 10MB와 5쪽, 사진은 7.5MB까지입니다.
      </p>
      <p className="notice mb-4">
        샘플 서류만 올려주세요. 실제 거래 서류는 올리지 마세요.{" "}
        <a href={SAMPLES} target="_blank" rel="noreferrer" className="underline">
          샘플 서류 받기
        </a>
        <br />
        올린 서류는 이 브라우저에서만 보입니다. 쿠키를 지우거나 30일 동안 새로 올리지 않으면 다시 볼 수
        없습니다.
      </p>
      {health.data?.ai_mode === "practice" && (
        <p className="notice mb-4">
          연습 모드입니다. AI를 호출하지 않고 저장해 둔 결과를 쓰므로 샘플 서류만 읽을 수 있습니다.
        </p>
      )}
      <div className="grid items-start gap-5 lg:grid-cols-2">
        {SLOTS.map((slot) => {
          const { data, error, reload } = loaded[slot];
          const name = TYPE_NAMES[TYPES[slot]];
          const problem = errors[slot] ?? error;
          return (
            <section key={slot} aria-label={name} className="min-w-0 border border-line bg-white p-4">
              <div className="mb-4 flex items-baseline justify-between gap-3 border-b-2 border-brand pb-2">
                <h2 className="text-xl font-bold text-brand-dark">{name}</h2>
                {ids[slot] !== null && (
                  <button
                    type="button"
                    className="text-[13px] text-brand underline"
                    disabled={busy}
                    onClick={() => router.replace(address({ ...ids, [slot]: null }))}
                  >
                    다른 파일 올리기
                  </button>
                )}
              </div>
              {problem && (
                <p role="alert" className="notice mb-3">
                  {problem}
                </p>
              )}
              {ids[slot] === null ? (
                <FilePicker
                  name={name}
                  file={files[slot]}
                  disabled={busy}
                  onChoose={(file) => choose(slot, file)}
                />
              ) : data ? (
                <Status document={data} onRetry={() => readAgain(slot)} onChanged={reload} />
              ) : (
                !error && <p role="status">불러오는 중입니다</p>
              )}
            </section>
          );
        })}
      </div>
      {errors.all && (
        <p role="alert" className="notice mt-4">
          {errors.all}
        </p>
      )}
      <div className="mt-5 flex flex-wrap items-center justify-end gap-3">
        {chosen.length > 0 ? (
          <button type="button" className="btn-main" disabled={busy} onClick={read}>
            {busy ? "올리는 중" : `${chosen.length}장 올리고 읽기`}
          </button>
        ) : (
          <>
            {ready("order") && statementId === null && (
              <button type="button" className="btn" disabled={busy} onClick={compare}>
                거래명세서는 나중에 올리기
              </button>
            )}
            <button
              type="button"
              className="btn-main"
              disabled={busy || !ready("order") || !ready("statement")}
              onClick={compare}
            >
              두 서류 대조하기
            </button>
          </>
        )}
      </div>
    </>
  );
}

function FilePicker({
  name,
  file,
  disabled,
  onChoose,
}: {
  name: string;
  file: File | null;
  disabled: boolean;
  onChoose: (file: File | null) => void;
}) {
  return (
    <label
      className="block rounded-md border-2 border-dashed border-line px-4 py-8 text-center focus-within:border-brand hover:border-brand"
      onDragOver={(event) => event.preventDefault()}
      onDrop={(event) => {
        event.preventDefault();
        if (!disabled && event.dataTransfer.files[0]) onChoose(event.dataTransfer.files[0]);
      }}
    >
      <span className="block font-semibold break-all">
        {file ? file.name : `${name} 파일을 고르거나 여기에 끌어다 놓으세요`}
      </span>
      {file && <span className="text-[13px] text-sub">누르면 다른 파일로 바꿀 수 있습니다</span>}
      <input
        type="file"
        aria-label={`${name} 파일`}
        className="sr-only"
        accept=".pdf,.jpg,.jpeg,.png"
        disabled={disabled}
        onChange={(event) => {
          const picked = event.target.files?.[0];
          if (picked) onChoose(picked);
          event.target.value = ""; // 같은 파일을 다시 골라도 알 수 있게 한다
        }}
      />
    </label>
  );
}

function Status({
  document,
  onRetry,
  onChanged,
}: {
  document: DocumentDetail;
  onRetry: () => void;
  onChanged: () => void;
}) {
  return (
    <>
      <p className="mb-3 break-all">
        <span className="mr-3 font-semibold text-sub">파일</span>
        {document.original_name}
        <a
          href={`/api/documents/${document.id}/file`}
          target="_blank"
          rel="noreferrer"
          className="ml-3 whitespace-nowrap text-brand underline"
        >
          원본 보기
        </a>
      </p>
      {document.status === "PROCESSING" && (
        <p role="status">서류를 읽는 중입니다. 몇 초 걸립니다.</p>
      )}
      {document.status === "FAILED" && (
        <div role="alert" className="notice">
          <p className="mb-2">{document.error ?? "서류를 읽지 못했습니다"}</p>
          <button type="button" className="btn text-ink" onClick={onRetry}>
            다시 읽기
          </button>
        </div>
      )}
      {document.status === "EXTRACTED" && (
        <DocumentValues document={document} onChanged={onChanged} />
      )}
    </>
  );
}
