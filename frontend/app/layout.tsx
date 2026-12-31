import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Matdae", template: "%s | Matdae" },
  description: "발주서와 거래명세서를 읽고 다른 부분을 보여줍니다",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body className="flex min-h-dvh flex-col">
        <header className="flex items-center justify-between border-b border-line bg-white px-5 py-3">
          <Link href="/" className="text-lg font-bold text-brand">
            Matdae
          </Link>
          <nav className="flex gap-5">
            <Link href="/" className="hover:underline">
              목록
            </Link>
            <Link href="/upload" className="hover:underline">
              서류 올리기
            </Link>
          </nav>
        </header>
        <main className="flex flex-1 flex-col">{children}</main>
      </body>
    </html>
  );
}
