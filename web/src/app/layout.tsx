import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Rajai Mode",
  description: "An honest AI notetaker that wakes you only when it matters.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="antialiased">{children}</body>
    </html>
  );
}
