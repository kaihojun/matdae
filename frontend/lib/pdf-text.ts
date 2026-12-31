import type { PDFPageProxy } from "pdfjs-dist";
import type { TextPiece } from "./locate";

/** 쪽의 글자와 위치. 돌아간 쪽도 화면에 보이는 방향으로 바꾼다. */
export async function readPieces(page: PDFPageProxy): Promise<TextPiece[]> {
  const view = page.getViewport({ scale: 1 });
  const [a, b, c, d, e, f] = view.transform as number[];
  const { items } = await page.getTextContent();
  return items.flatMap((item) => {
    if (!("str" in item)) return [];
    const [ta, tb, tc, td, tx, ty] = item.transform as number[];
    // 화면에서 옆으로 누운 글자는 행을 찾는 데 쓰지 않는다
    if (Math.abs(b * ta + d * tb) > Math.abs(a * ta + c * tb) * 0.1) return [];
    const height = Math.hypot(a * tc + c * td, b * tc + d * td);
    return [
      {
        text: item.str,
        x: (a * tx + c * ty + e) / view.width,
        y: (b * tx + d * ty + f - height) / view.height,
        width: item.width / view.width,
        height: height / view.height,
      },
    ];
  });
}
