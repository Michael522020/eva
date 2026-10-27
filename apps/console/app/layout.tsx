import "./globals.css";
import Link from "next/link";
import type { ReactNode } from "react";

export const metadata = {
  title: "Eva 人审台",
  description: "多语种询盘应答草稿审核",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <header className="flex items-center gap-6 border-b bg-white px-6 py-3">
          <strong>Eva 人审台</strong>
          <nav className="flex gap-4 text-sm">
            <Link href="/review">待审队列</Link>
            <Link href="/dashboard">看板</Link>
            <Link href="/audit">审计</Link>
          </nav>
          <span className="ml-auto text-xs text-red-600">占位数据，自动发送已关闭</span>
        </header>
        <main className="p-6">{children}</main>
      </body>
    </html>
  );
}
