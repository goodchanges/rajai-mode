import type { Metadata, Viewport } from "next";
import Link from "next/link";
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
      <body className="flex min-h-dvh flex-col items-center justify-center px-4 py-8 antialiased">
        <Link
          href="/settings"
          className="mb-6 inline-flex min-h-11 items-center gap-2 text-[22px] font-semibold tracking-tight sm:mb-8"
        >
          <svg aria-hidden="true" width="34" height="34" viewBox="0 0 36 36" fill="#b6acff">
            <path d="M17 3A15 15 0 1 0 33 21 13 13 0 0 1 17 3Z" />
            <path d="M26 2q.6 6.3 6 7-5.4.7-6 7-.6-6.3-6-7 5.4-.7 6-7Z" fill="#fff" />
          </svg>
          Rajai Mode
        </Link>
        <main className="w-full max-w-[30rem] overflow-hidden rounded-[28px] border border-white/10 bg-panel shadow-2xl shadow-black/25">
          {children}
        </main>
      </body>
    </html>
  );
}
