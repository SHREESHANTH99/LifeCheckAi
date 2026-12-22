"use client";

import { SafetyProvider } from "@/app/context/SafetyContext";
import { ThemeProvider } from "@/app/context/ThemeContext";
import { VoiceProvider } from "@/app/context/VoiceContext";
import { QueryProvider } from "@/app/providers/QueryProvider";
import { Navbar } from "@/components/layout/Navbar";
import { Footer } from "@/components/layout/Footer";
import { ToastContainer } from "@/components/ui/Toast";
import { CommandPalette } from "@/components/command/CommandPalette";
import { CommandPaletteProvider } from "@/hooks/useCommandPalette";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { MotionConfig } from "framer-motion";

function LayoutShell({ children }: { children: ReactNode }) {
  const router = useRouter();

  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-3 focus:z-[120] focus:rounded-lg focus:bg-accent-primary focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-accent-ink"
      >
        Skip to main content
      </a>
      <Navbar />
      <main id="main-content" className="flex-1 pt-16">
        {children}
      </main>
      <Footer />
      <ToastContainer />
      <CommandPalette
        onCitySelect={(city) => router.push(`/dashboard?city=${encodeURIComponent(city)}`)}
        onVoiceBriefing={() => window.dispatchEvent(new CustomEvent("lifecheck:voice-briefing"))}
        onLocateMe={() => window.dispatchEvent(new CustomEvent("lifecheck:locate-me"))}
      />
    </div>
  );
}

export function ClientLayout({ children }: { children: ReactNode }) {
  return (
    <ThemeProvider>
      <QueryProvider>
        <VoiceProvider>
          <SafetyProvider>
            <CommandPaletteProvider>
              <MotionConfig reducedMotion="user">
                <LayoutShell>{children}</LayoutShell>
              </MotionConfig>
            </CommandPaletteProvider>
          </SafetyProvider>
        </VoiceProvider>
      </QueryProvider>
    </ThemeProvider>
  );
}
