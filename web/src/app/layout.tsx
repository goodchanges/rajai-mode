import type { Metadata, Viewport } from "next";
import Link from "next/link";
import { Suspense } from "react";
import Navigation from "./navigation";
import "./globals.css";

export const metadata: Metadata = {
  title: "Rajai Mode",
  description: "An honest AI notetaker that wakes you only when it matters.",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icon-192.png", apple: "/icon-192.png" },
  appleWebApp: { capable: true, title: "Rajai Mode" },
};

export const viewport: Viewport = { themeColor: "#090e1d" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="min-h-dvh antialiased">
        <header className="border-b border-white/10 bg-[#0c1122]">
          <div className="shell flex flex-col items-center justify-between sm:flex-row">
            <Link href="/" className="flex min-h-14 items-center gap-2 text-[22px] font-semibold tracking-tight">
              <svg aria-hidden="true" width="32" height="32" viewBox="0 0 36 36" fill="#b6acff">
                <path d="M17 3A15 15 0 1 0 33 21 13 13 0 0 1 17 3Z" />
                <path d="M26 2q.6 6.3 6 7-5.4.7-6 7-.6-6.3-6-7 5.4-.7 6-7Z" fill="#fff" />
              </svg>
              Rajai Mode
            </Link>
            <Suspense fallback={<div className="h-12 sm:h-20" />}>
              <Navigation />
            </Suspense>
          </div>
        </header>
        <main className="shell py-6 sm:py-10">
          {children}
        </main>
      </body>
    </html>
  );
}
