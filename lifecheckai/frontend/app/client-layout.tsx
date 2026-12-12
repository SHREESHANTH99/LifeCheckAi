"use client";

import { SafetyProvider } from "@/app/context/SafetyContext";
import { VoiceProvider } from "@/app/context/VoiceContext";
import { Navbar } from "@/components/layout/Navbar";
import { Footer } from "@/components/layout/Footer";
import { ToastContainer } from "@/components/ui/Toast";
import { CommandPalette } from "@/components/command/CommandPalette";
import { CommandPaletteProvider } from "@/hooks/useCommandPalette";
import { useRouter, usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { MotionConfig } from "framer-motion";

function LayoutShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const isLanding = pathname === "/";

  return (
    <>
      <Navbar />
      <main className="pt-16 min-h-screen transition-all duration-300">
        {children}
      </main>
      {isLanding && <Footer />}
      <ToastContainer />
      <CommandPalette
        onCitySelect={(city) => router.push(`/dashboard?city=${encodeURIComponent(city)}`)}
        onVoiceBriefing={() => window.dispatchEvent(new CustomEvent("lifecheck:voice-briefing"))}
        onLocateMe={() => window.dispatchEvent(new CustomEvent("lifecheck:locate-me"))}
      />
    </>
  );
}

import { QueryProvider } from "@/app/providers/QueryProvider";

export function ClientLayout({ children }: { children: ReactNode }) {
  return (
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
  );
}

