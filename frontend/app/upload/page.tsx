import type { Metadata } from "next";
import { Upload } from "@/components/upload";

export const metadata: Metadata = { title: "서류 올리기" };

function toId(value: string | string[] | undefined): number | null {
  return typeof value === "string" && /^[1-9]\d{0,8}$/.test(value) ? Number(value) : null;
}

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { order, statement } = await searchParams;
  return (
    <div className="page">
      <Upload orderId={toId(order)} statementId={toId(statement)} />
    </div>
  );
}
