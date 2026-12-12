import { LogoMark } from "@/components/ui/LogoMark";

export function Footer() {
  return (
    <footer className="border-t border-border-default bg-bg-secondary">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-5 text-sm text-text-secondary sm:px-8">
        <span className="flex items-center gap-2"><LogoMark size={19} className="text-accent-primary" /> LifeCheck AI</span>
        <a className="underline underline-offset-4" href="https://github.com/SHREESHANTH99/LifeCheckAi">Project on GitHub</a>
      </div>
    </footer>
  );
}
