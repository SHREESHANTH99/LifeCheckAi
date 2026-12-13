"use client";

import { useRef } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu } from "lucide-react";
import { LogoMark } from "@/components/ui/LogoMark";

const links = [
  { href: "/dashboard", label: "Conditions" },
  { href: "/water", label: "Water" },
  { href: "/map", label: "Map" },
  { href: "/alerts", label: "Alerts" },
  { href: "/chat", label: "Chat" },
];

export function Navbar() {
  const pathname = usePathname();
  const menu = useRef<HTMLDetailsElement>(null);
  const summary = useRef<HTMLElement>(null);

  const navLinks = (close: boolean) => links.map(({ href, label }) => (
    <Link key={href} href={href} aria-current={pathname === href ? "page" : undefined}
      onClick={close ? () => { if (menu.current) menu.current.open = false; } : undefined}
      className={`rounded-md px-3 py-2 text-sm font-medium ${pathname === href
        ? "bg-white/10 text-accent-primary"
        : "text-text-secondary hover:bg-white/5 hover:text-text-primary"}`}>
      {label}
    </Link>
  ));

  return (
    <nav aria-label="Main navigation" className="fixed inset-x-0 top-0 z-50 h-16 border-b border-border-default bg-bg-primary">
      <div className="mx-auto flex h-full max-w-7xl items-center justify-between gap-4 px-4 sm:px-8">
        <Link href="/" className="flex items-center gap-2 rounded-md font-semibold text-text-primary">
          <LogoMark size={26} className="shrink-0 text-accent-primary" />
          <span>LifeCheck AI</span>
        </Link>
        <div className="hidden items-center gap-1 sm:flex">{navLinks(false)}</div>
        <details ref={menu} className="relative sm:hidden" onKeyDown={(event) => {
          if (event.key !== "Escape" || !menu.current?.open) return;
          menu.current.open = false;
          summary.current?.focus();
        }}>
          <summary ref={summary} className="flex cursor-pointer items-center gap-2 rounded-lg border border-border-default px-3 py-2 text-sm">
            <Menu size={17} aria-hidden="true" /> Menu
          </summary>
          <div className="absolute right-0 top-full mt-2 flex min-w-40 flex-col gap-1 rounded-lg border border-border-default bg-bg-secondary p-2 shadow-lg">
            {navLinks(true)}
          </div>
        </details>
      </div>
    </nav>
  );
}
