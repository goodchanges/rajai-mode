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
    <nav aria-label="Main" className="flex w-full justify-between gap-1 sm:w-auto sm:gap-2">
      {links.map(([href, label, icon]) => (
        <Link key={href} href={href} aria-current={path === href ? "page" : undefined}
          className="my-1.5 flex min-h-11 items-center gap-1.5 rounded-full px-2.5 text-[13.5px] font-medium whitespace-nowrap text-muted transition-colors hover:text-ink aria-[current=page]:bg-cotton aria-[current=page]:text-indigo sm:my-2.5 sm:gap-2 sm:px-4 sm:text-[0.95rem]">
          <Icon name={icon} size={18} />
          {label}
        </Link>
      ))}
    </nav>
  );
}
