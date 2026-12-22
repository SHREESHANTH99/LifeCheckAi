"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu, Search } from "lucide-react";
import { LogoMark } from "@/components/ui/LogoMark";
import { useCommandPalette } from "@/hooks/useCommandPalette";

const links = [
  { href: "/dashboard", label: "Conditions" },
  { href: "/water", label: "Water" },
  { href: "/map", label: "Map" },
  { href: "/alerts", label: "Alerts" },
  { href: "/chat", label: "Assistant" },
];

export function Navbar() {
  const pathname = usePathname();
  const { open: openPalette } = useCommandPalette();
  const menu = useRef<HTMLDetailsElement>(null);
  const summary = useRef<HTMLElement>(null);

  useEffect(() => {
    const closeOnOutsideClick = (event: MouseEvent) => {
      if (menu.current?.open && !menu.current.contains(event.target as Node)) {
        menu.current.open = false;
      }
    };
    document.addEventListener("mousedown", closeOnOutsideClick);
    return () => document.removeEventListener("mousedown", closeOnOutsideClick);
  }, []);

  const navLinks = (close: boolean) =>
    links.map(({ href, label }) => {
      const active = pathname === href;
      return (
        <Link
          key={href}
          href={href}
          aria-current={active ? "page" : undefined}
          onClick={close ? () => { if (menu.current) menu.current.open = false; } : undefined}
          className={`rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
            active
              ? "bg-accent-primary/12 text-accent-primary"
              : "text-text-secondary hover:bg-white/[0.04] hover:text-text-primary"
          }`}
        >
          {label}
        </Link>
      );
    });

  return (
    <nav
      aria-label="Main navigation"
      className="fixed inset-x-0 top-0 z-50 h-16 border-b border-border-default bg-bg-primary/90 backdrop-blur-md"
    >
      <div className="mx-auto flex h-full max-w-7xl items-center justify-between gap-4 px-4 sm:px-8">
        <Link
          href="/"
          className="flex items-center gap-2.5 rounded-lg py-1 font-semibold tracking-tight text-text-primary transition-opacity hover:opacity-90"
        >
          <LogoMark size={24} className="shrink-0 text-accent-primary" />
          <span className="text-[15px]">LifeCheck AI</span>
        </Link>

        <div className="hidden items-center gap-1 sm:flex">
          {navLinks(false)}
          <button
            type="button"
            onClick={openPalette}
            aria-label="Open quick search"
            className="ml-2 inline-flex items-center gap-2 rounded-lg border border-border-default bg-bg-card px-2.5 py-1.5 text-xs text-text-secondary transition-colors hover:border-border-light hover:text-text-primary"
          >
            <Search size={13} aria-hidden="true" />
            <span className="hidden md:inline">Quick jump</span>
            <kbd className="rounded border border-border-default bg-bg-secondary px-1.5 py-0.5 font-mono text-[10px] text-text-muted">
              Ctrl K
            </kbd>
          </button>
        </div>

        <details
          ref={menu}
          className="relative sm:hidden"
          onKeyDown={(event) => {
            if (event.key !== "Escape" || !menu.current?.open) return;
            menu.current.open = false;
            summary.current?.focus();
          }}
        >
          <summary
            ref={summary}
            className="flex min-h-10 cursor-pointer list-none items-center gap-2 rounded-lg border border-border-default bg-bg-card px-3 py-2 text-sm font-medium text-text-primary [&::-webkit-details-marker]:hidden"
          >
            <Menu size={16} aria-hidden="true" /> Menu
          </summary>
          <div className="absolute right-0 top-full mt-2 flex min-w-48 flex-col gap-1 rounded-xl border border-border-default bg-bg-card p-2 shadow-xl">
            {navLinks(true)}
            <button
              type="button"
              onClick={() => {
                if (menu.current) menu.current.open = false;
                openPalette();
              }}
              className="mt-1 flex items-center gap-2 rounded-lg border-t border-border-default px-3 pt-2.5 pb-2 text-left text-sm text-text-secondary hover:text-text-primary"
            >
              <Search size={14} aria-hidden="true" /> Quick search
            </button>
          </div>
        </details>
      </div>
    </nav>
  );
}
