import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ReconciliationView } from "@/components/reconciliation-view";

export const metadata: Metadata = { title: "대조 결과" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[1-9]\d{0,8}$/.test(id)) notFound();
  return <ReconciliationView id={Number(id)} />;
}
