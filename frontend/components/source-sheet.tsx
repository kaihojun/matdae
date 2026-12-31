"use client";

import type { PDFPageProxy } from "pdfjs-dist";
import { useEffect, useMemo, useRef, useState } from "react";
import { type DocumentLine, type DocumentSummary, TYPE_NAMES } from "@/lib/api";
import { locate, type TextPiece } from "@/lib/locate";
import { readPieces } from "@/lib/pdf-text";

const RENDER_WIDTH = 1600; // 확대해도 흐리지 않게 크게 그려 줄여 보여준다

type Page = { proxy: PDFPageProxy; pieces: TextPiece[]; ratio: number };

/** 원본 한 장. 고른 품목의 행을 찾으면 강조하고, 못 찾으면 쪽과 순서를 글로만 알려준다. */
export function SourceSheet({
  document,
  line,
  missing,
}: {
  document: DocumentSummary & { content_type?: string };
  line: DocumentLine | null;
  missing: boolean;
}) {
  const url = `/api/documents/${document.id}/file`;
  const isPdf = document.content_type === "application/pdf";
  const { pages, error } = usePdf(isPdf ? url : null);
  const scroller = useRef<HTMLDivElement>(null);
  const mark = useRef<HTMLDivElement>(null);
  const name = TYPE_NAMES[document.doc_type];

  const box = useMemo(
    () => (line && pages ? locate(pages[line.page - 1]?.pieces ?? [], line) : null),
    [pages, line],
  );

  useEffect(() => {
    if (!box || !mark.current || !scroller.current) return;
    const outer = scroller.current.getBoundingClientRect();
    const inner = mark.current.getBoundingClientRect();
    scroller.current.scrollTop += inner.top + inner.height / 2 - outer.top - outer.height / 2;
  }, [box]);

  const place = line ? `${line.page}쪽 ${line.position}번째 품목` : missing ? "해당 품목 없음" : "";
  const unsure = line !== null && box === null && (pages !== null || !isPdf);

  return (
    <section
      aria-label={`${name} 원본`}
      className="flex min-h-0 flex-1 flex-col border border-[#c3ccd5] bg-white"
    >
      <div className="flex justify-between gap-3 border-b border-line px-3 py-1.5 text-[13px]">
        <h2 className="font-bold">{name}</h2>
        <p className="text-right text-sub">
          {place}
          {unsure && " (위치를 표시하지 못했습니다)"}
        </p>
      </div>
      {/* 키보드로도 스크롤할 수 있게 초점을 받는다 */}
      <div ref={scroller} tabIndex={0} aria-label={`${name} 스크롤`} className="min-h-0 flex-1 overflow-auto">
        {error && (
          <p role="alert" className="notice m-3">
            {error}{" "}
            <a href={url} target="_blank" rel="noreferrer" className="underline">
              새 창에서 열기
            </a>
          </p>
        )}
        {document.content_type && !isPdf && (
          // eslint-disable-next-line @next/next/no-img-element -- 올린 원본을 그대로 보여준다
          <img src={url} alt={`${name} 원본 사진`} className="w-full" />
        )}
        {isPdf && !pages && !error && (
          <p role="status" className="p-3">
            원본을 불러오는 중입니다
          </p>
        )}
        {pages?.map((page, i) => (
          <div key={i} className="relative border-b border-line last:border-b-0">
            <PageCanvas page={page} label={`${name} ${i + 1}쪽`} />
            {box && line?.page === i + 1 && (
              <div
                ref={mark}
                data-testid="mark"
                className="pointer-events-none absolute bg-[#ffd86b]/40 mix-blend-multiply outline-2 outline-[#b97900]"
                style={{
                  left: `${box.x * 100}%`,
                  top: `${box.y * 100}%`,
                  width: `${box.width * 100}%`,
                  height: `${box.height * 100}%`,
                }}
              />
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

function usePdf(url: string | null) {
  const [state, setState] = useState<{ pages: Page[] | null; error: string | null }>({
    pages: null,
    error: null,
  });
  useEffect(() => {
    if (url === null) return;
    let stopped = false;
    let close: (() => Promise<void>) | undefined;
    const load = async () => {
      try {
        const pdfjs = await import("pdfjs-dist");
        if (stopped) return;
        pdfjs.GlobalWorkerOptions.workerSrc = "/pdfjs/pdf.worker.min.mjs";
        const task = pdfjs.getDocument({
          url,
          cMapUrl: "/pdfjs/cmaps/",
          standardFontDataUrl: "/pdfjs/standard_fonts/",
          wasmUrl: "/pdfjs/wasm/",
          iccUrl: "/pdfjs/iccs/",
        });
        close = () => task.destroy();
        const pdf = await task.promise;
        const pages = await Promise.all(
          Array.from({ length: pdf.numPages }, async (_, i) => {
            const proxy = await pdf.getPage(i + 1);
            const { width, height } = proxy.getViewport({ scale: 1 });
            return { proxy, pieces: await readPieces(proxy), ratio: width / height };
          }),
        );
        if (!stopped) setState({ pages, error: null });
      } catch {
        if (!stopped) setState({ pages: null, error: "원본을 보여주지 못했습니다." });
      }
    };
    void load();
    return () => {
      stopped = true;
      void close?.();
    };
  }, [url]);
  return state;
}

function PageCanvas({ page, label }: { page: Page; label: string }) {
  const holder = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // 같은 캔버스에 두 번 그릴 수 없어 그릴 때마다 새로 만든다
    const canvas = window.document.createElement("canvas");
    const scale = RENDER_WIDTH / page.proxy.getViewport({ scale: 1 }).width;
    const viewport = page.proxy.getViewport({ scale });
    canvas.width = Math.floor(viewport.width);
    canvas.height = Math.floor(viewport.height);
    canvas.style.width = "100%";
    canvas.style.display = "block";
    holder.current?.replaceChildren(canvas);
    const task = page.proxy.render({ canvas, viewport });
    task.promise.catch(() => {}); // 그리다 화면을 떠나면 취소된다
    return () => task.cancel();
  }, [page]);
  return <div ref={holder} role="img" aria-label={label} style={{ aspectRatio: page.ratio }} />;
}
