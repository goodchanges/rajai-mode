import type { Metadata, Viewport } from "next";
import { Figtree, Young_Serif } from "next/font/google";
import Link from "next/link";
import { Suspense } from "react";
import Navigation from "./navigation";
import "./globals.css";

const figtree = Figtree({ subsets: ["latin"], variable: "--font-figtree", display: "swap" });
const youngSerif = Young_Serif({ subsets: ["latin"], weight: "400", variable: "--font-young-serif", display: "swap" });

export const metadata: Metadata = {
  title: "Rajai Mode",
  description: "An honest AI notetaker that wakes you only when it matters.",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icon-192.png", apple: "/icon-192.png" },
  appleWebApp: { capable: true, title: "Rajai Mode", statusBarStyle: "default" },
};

export const viewport: Viewport = { themeColor: "#dde3ea" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={figtree.variable + " " + youngSerif.variable}>
      <body className="min-h-dvh antialiased">
        <header className="sticky top-0 z-20 border-b border-line/70 bg-fog/85 backdrop-blur-md">
          <div className="shell flex flex-col items-center justify-between sm:flex-row">
            <Link href="/" className="flex min-h-14 items-center gap-2.5 font-serif text-[22px] text-ink">
              <svg aria-hidden="true" width="30" height="30" viewBox="0 0 36 36">
                <path d="M17 3A15 15 0 1 0 33 21 13 13 0 0 1 17 3Z" fill="#26346b" />
                <circle cx="27" cy="9" r="3" fill="#e2a72e" />
              </svg>
              Rajai Mode
            </Link>
            <Suspense fallback={<div className="h-12 sm:h-16" />}>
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
