"use client";

import { motion } from "framer-motion";
import { AlertTriangle } from "lucide-react";
import type { PersonalizedRisk } from "@/lib/profileRisk";
import type { ProfileConfig } from "@/components/profile/HealthProfileSelector";

interface PersonalRiskCardProps {
  risk: PersonalizedRisk;
  profile: ProfileConfig;
  onChangeProfile: () => void;
}

export function PersonalRiskCard({ risk, profile, onChangeProfile }: PersonalRiskCardProps) {
  const tone =
    risk.personalRiskLevel === "safe"
      ? { border: "border-safe/40", text: "text-safe", ring: "border-safe/60" }
      : risk.personalRiskLevel === "caution"
      ? { border: "border-warning/40", text: "text-warning", ring: "border-warning/60" }
      : { border: "border-danger/40", text: "text-danger", ring: "border-danger/60" };

  return (
    <motion.section
      aria-label="Personalized risk level"
      initial={{ opacity: 0, y: -8 }}
      animate={{ opacity: 1, y: 0 }}
      className={`card border ${tone.border}`}
    >
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="text-xs font-medium uppercase tracking-wider text-text-muted">Personal Risk Assessment</p>
          <p className={`mt-1 text-xl font-semibold ${tone.text}`}>{profile.label} profile</p>
          <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-text-secondary">{risk.personalAdvice}</p>
        </div>
        <div
          className={`flex h-20 w-20 shrink-0 flex-col items-center justify-center rounded-full border-2 bg-bg-secondary/60 ${tone.ring}`}
        >
          <span className={`font-mono text-2xl font-semibold tabular-nums ${tone.text}`}>{risk.riskScore}</span>
          <span className="text-[10px] uppercase tracking-wider text-text-muted">Score</span>
        </div>
      </div>

      {risk.profileWarnings.length > 0 && (
        <ul className="mt-4 space-y-1.5 border-t border-border-default pt-3">
          {risk.profileWarnings.map((warning) => (
            <li key={warning} className="flex items-start gap-2 text-sm text-warning">
              <AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
              <span>{warning}</span>
            </li>
          ))}
        </ul>
      )}

      <button
        type="button"
        onClick={onChangeProfile}
        className="mt-4 cursor-pointer text-xs font-medium text-accent-primary underline underline-offset-4 hover:brightness-110"
      >
        Change profile
      </button>
    </motion.section>
  );
}
