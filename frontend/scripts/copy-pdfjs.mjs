// pdf.js가 실행 중에 불러오는 파일을 public에 둔다. dev와 build 앞에서 돈다
import { cpSync, mkdirSync, rmSync } from "node:fs";

const from = new URL("../node_modules/pdfjs-dist/", import.meta.url);
const to = new URL("../public/pdfjs/", import.meta.url);

rmSync(to, { recursive: true, force: true });
mkdirSync(to, { recursive: true });
cpSync(new URL("build/pdf.worker.min.mjs", from), new URL("pdf.worker.min.mjs", to));
// 글꼴이 들어 있지 않은 한글 PDF에는 cmaps가, 스캔한 PDF에는 wasm이 필요하다
for (const folder of ["cmaps", "standard_fonts", "wasm", "iccs"]) {
  cpSync(new URL(folder, from), new URL(folder, to), { recursive: true });
}
