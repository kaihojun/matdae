/** PDF의 글자 위치에서 품목 행을 찾는다. 확실하지 않으면 null을 돌려준다. */

/** 쪽의 왼쪽 위가 (0, 0), 오른쪽 아래가 (1, 1)이다. */
export type Box = { x: number; y: number; width: number; height: number };
export type TextPiece = Box & { text: string };

/** AI가 읽은 값. 원본에서 찾는 것이므로 고친 값은 쓰지 않는다. */
export type Wanted = {
  item_name: string | null;
  spec: string | null;
  quantity: string | null;
  unit_price: string | null;
  amount: string | null;
};

type Row = { pieces: TextPiece[]; text: string };

export function locate(pieces: TextPiece[], wanted: Wanted): Box | null {
  const rows = toRows(pieces);
  const numbers = [wanted.quantity, wanted.unit_price, wanted.amount].filter((n) => n !== null);
  const hasNumbers = (row: Row) => numbers.every((n) => hasNumber(row.text, n));

  const name = wanted.item_name && squeeze(wanted.item_name);
  let found = name ? rows.filter((row) => squeeze(row.text).includes(name) && hasNumbers(row)) : [];
  if (found.length > 1 && wanted.spec) {
    const spec = squeeze(wanted.spec);
    found = found.filter((row) => squeeze(row.text).includes(spec));
  }
  // 품목명이 두 줄로 나뉘면 숫자 세 개가 모두 맞는 행을 찾는다
  if (found.length === 0 && numbers.length === 3) found = rows.filter(hasNumbers);
  return found.length === 1 ? around(found[0].pieces) : null;
}

/** 높이가 겹치는 글자를 한 행으로 묶는다. */
function toRows(pieces: TextPiece[]): Row[] {
  const groups: TextPiece[][] = [];
  const middle = (piece: TextPiece) => piece.y + piece.height / 2;
  for (const piece of pieces
    .filter((p) => p.text.trim())
    .sort((a, b) => middle(a) - middle(b))) {
    const last = groups.at(-1)?.[0];
    const same =
      last && middle(piece) - middle(last) < Math.min(piece.height, last.height) / 2;
    if (same) groups[groups.length - 1].push(piece);
    else groups.push([piece]);
  }
  return groups.map((group) => {
    const sorted = group.sort((a, b) => a.x - b.x);
    let text = "";
    sorted.forEach((piece, i) => {
      const before = sorted[i - 1];
      // 한 칸의 글자가 글꼴에 따라 나뉘기도 하므로 붙어 있으면 이어 적는다
      const apart = before && piece.x - (before.x + before.width) > piece.height * 0.15;
      text += (apart ? " " : "") + piece.text;
    });
    return { pieces: sorted, text: text.normalize("NFKC").replace(/(\d),(?=\d{3})/g, "$1") };
  });
}

function squeeze(text: string): string {
  return text.normalize("NFKC").replace(/(\d),(?=\d{3})/g, "$1").replace(/\s+/g, "");
}

/** 15000을 찾을 때 115000이나 15000.5에 걸리지 않게 한다. */
function hasNumber(text: string, number: string): boolean {
  const short = number.includes(".") ? number.replace(/\.?0+$/, "") : number;
  const escaped = short.replace(".", "\\.");
  return new RegExp(`(?<![\\d.])${escaped}(?:\\.0+)?(?!\\d|\\.\\d)`).test(text);
}

function around(pieces: TextPiece[]): Box {
  const x = Math.min(...pieces.map((p) => p.x));
  const y = Math.min(...pieces.map((p) => p.y));
  const right = Math.max(...pieces.map((p) => p.x + p.width));
  const bottom = Math.max(...pieces.map((p) => p.y + p.height));
  const gap = (bottom - y) * 0.35;
  return { x: x - 0.008, y: y - gap, width: right - x + 0.016, height: bottom - y + gap * 2 };
}
