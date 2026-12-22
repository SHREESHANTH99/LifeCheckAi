import Link from "next/link";
import { LogoMark } from "@/components/ui/LogoMark";

export function Footer() {
  return (
    <footer className="mt-16 border-t border-border-default bg-bg-card/60">
      <div className="mx-auto flex max-w-7xl flex-col gap-4 px-4 py-6 text-xs text-text-secondary sm:flex-row sm:items-center sm:justify-between sm:px-8">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="flex items-center gap-2 text-sm font-medium text-text-primary">
            <LogoMark size={18} className="text-accent-primary" /> LifeCheck AI
          </span>
          <span aria-hidden="true" className="text-border-light">·</span>
          <span>Data: OpenAQ, Open-Meteo / CAMS, CGWB, CPCB, IMD, IN-GRES, JJM WQMIS, NASA FIRMS, NDMA SACHET</span>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <Link href="/dashboard" className="transition-colors hover:text-text-primary">Conditions</Link>
          <Link href="/water" className="transition-colors hover:text-text-primary">Water</Link>
          <Link href="/map" className="transition-colors hover:text-text-primary">Map</Link>
          <a
            className="underline decoration-border-light underline-offset-4 transition-colors hover:text-text-primary"
            href="https://github.com/SHREESHANTH99/LifeCheckAi"
            target="_blank"
            rel="noopener noreferrer"
          >
            GitHub
          </a>
        </div>
      </div>
    </footer>
  );
}
