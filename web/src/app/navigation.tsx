"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Icon } from "./ui";

const links = [
  ["/", "Dashboard", "grid"],
  ["/new", "New meeting", "calendar"],
  ["/settings", "Settings", "settings"],
] as const;

export default function Navigation() {
  const path = usePathname();
  return (
    <nav aria-label="Main" className="flex w-full justify-between gap-1 sm:w-auto sm:gap-7">
      {links.map(([href, label, icon]) => (
        <Link key={href} href={href} aria-current={path === href ? "page" : undefined}
          className="flex min-h-12 items-center gap-1.5 border-b-2 border-transparent text-sm font-medium text-muted transition-colors hover:text-white aria-[current=page]:border-accent aria-[current=page]:text-accent sm:min-h-20 sm:gap-2 sm:px-1 sm:text-base">
          <Icon name={icon} size={18} />
          {label}
        </Link>
      ))}
    </nav>
  );
}
