import type { LineField, TotalField, Values } from "./api";
import { formatNumber } from "./format";

export type Field<F> = { key: F; name: string; number: boolean };

export const LINE_FIELDS: Field<LineField>[] = [
  { key: "item_name", name: "품목", number: false },
  { key: "spec", name: "규격", number: false },
  { key: "quantity", name: "수량", number: true },
  { key: "unit", name: "단위", number: false },
  { key: "unit_price", name: "단가", number: true },
  { key: "amount", name: "금액", number: true },
];
export const TOTAL_FIELDS: Field<TotalField>[] = [
  { key: "supply_amount", name: "공급가액", number: true },
  { key: "tax_amount", name: "세액", number: true },
  { key: "total_amount", name: "합계", number: true },
];

export function show(value: string | null, number: boolean): string {
  return value === null ? "" : number ? formatNumber(value) : value;
}

/** 지금 쓰는 값. 고친 값이 있으면 그것을 쓴다. */
export function current<F extends string>(from: Values<F>, field: Field<F>): string {
  return show(from[`corrected_${field.key}`] ?? from[field.key], field.number);
}

/** 품목명과 규격을 이어 적은 이름. */
export function fullName(line: Values<LineField>): string {
  const name = line.corrected_item_name ?? line.item_name;
  const spec = line.corrected_spec ?? line.spec;
  return [name, spec].filter(Boolean).join(" ") || "품목명 없음";
}
