"use client";

import { useEffect, useMemo, useState } from "react";
import { motion } from "framer-motion";
import { Volume2, VolumeX, Square, Loader2 } from "lucide-react";
import type { SafetyData } from "@/types";
import { showToast } from "@/components/ui/Toast";
import { speakSafetyBriefing, stopSpeaking } from "@/lib/voice";

type AudioState = "idle" | "loading" | "playing" | "error";

interface VoiceBriefingButtonProps {
  safetyData: SafetyData | null;
}

export function VoiceBriefingButton({ safetyData }: VoiceBriefingButtonProps) {
  const [state, setState] = useState<AudioState>("idle");
  const disabled = useMemo(() => !safetyData, [safetyData]);

  useEffect(() => {
    const onPlayBriefing = () => {
      if (!safetyData || state === "loading") return;
      if (state === "playing") {
        stopSpeaking();
        setState("idle");
        return;
      }
      setState("loading");
      speakSafetyBriefing(safetyData, {
        onStart: () => setState("playing"),
        onEnd: () => setState("idle"),
      })
        .then(() => setState("idle"))
        .catch((err: unknown) => {
          setState("error");
          const message = err instanceof Error ? err.message : "Audio unavailable right now.";
          showToast("warning", message);
        });
    };

    window.addEventListener("lifecheck:voice-briefing", onPlayBriefing);
    return () => window.removeEventListener("lifecheck:voice-briefing", onPlayBriefing);
  }, [safetyData, state]);

  useEffect(() => {
    if (state !== "error") return;
    const timer = setTimeout(() => setState("idle"), 3000);
    return () => clearTimeout(timer);
  }, [state]);

  const onClick = async () => {
    if (disabled || !safetyData) return;

    if (state === "playing") {
      stopSpeaking();
      setState("idle");
      return;
    }

    setState("loading");
    try {
      await speakSafetyBriefing(safetyData, {
        onStart: () => setState("playing"),
        onEnd: () => setState("idle"),
      });
      setState("idle");
    } catch (err: unknown) {
      setState("error");
      const message = err instanceof Error ? err.message : "Audio unavailable";
      showToast("warning", message);
    }
  };

  const icon =
    state === "loading" ? (
      <Loader2 size={16} className="animate-spin" aria-hidden="true" />
    ) : state === "playing" ? (
      <Square size={15} aria-hidden="true" />
    ) : state === "error" ? (
      <VolumeX size={16} aria-hidden="true" />
    ) : (
      <Volume2 size={16} aria-hidden="true" />
    );

  const label =
    state === "loading"
      ? "Preparing…"
      : state === "playing"
      ? "Stop briefing"
      : state === "error"
      ? "Audio unavailable"
      : "Listen";

  return (
    <motion.button
      type="button"
      whileTap={{ scale: 0.97 }}
      onClick={onClick}
      disabled={disabled}
      className={`fixed bottom-5 right-5 z-[70] flex min-h-11 items-center justify-center gap-2 rounded-full border px-4 text-xs font-semibold shadow-xl backdrop-blur-md transition-colors ${
        state === "error"
          ? "border-danger/50 bg-bg-card/95 text-danger"
          : "border-accent-primary/45 bg-bg-card/95 text-text-primary hover:border-accent-primary"
      } ${disabled ? "cursor-not-allowed opacity-40" : "cursor-pointer"}`}
      title="Listen to spoken safety briefing"
      aria-label={state === "playing" ? "Stop safety briefing" : "Listen to safety briefing"}
    >
      <span className="text-accent-primary">{icon}</span>
      <span>{label}</span>
    </motion.button>
  );
}
