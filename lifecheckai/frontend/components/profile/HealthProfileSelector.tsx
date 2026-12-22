"use client";

import { useEffect, useMemo, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { UserCheck, ChevronDown, ChevronUp } from "lucide-react";

export type HealthProfile =
  | "general"
  | "asthma"
  | "pregnant"
  | "elderly"
  | "child"
  | "athlete";

export interface ProfileConfig {
  id: HealthProfile;
  emoji: string;
  label: string;
  description: string;
  aqiMultiplier: number;
  uvMultiplier: number;
  heatThreshold: number;
  coldThreshold: number;
}

const STORAGE_KEY = "lifecheck_health_profile";

export const PROFILES: ProfileConfig[] = [
  { id: "general", emoji: "👤", label: "General", description: "Standard adult risk thresholds", aqiMultiplier: 1, uvMultiplier: 1, heatThreshold: 40, coldThreshold: 5 },
  { id: "asthma", emoji: "🫁", label: "Asthma", description: "Higher sensitivity to PM2.5 and ozone", aqiMultiplier: 0.6, uvMultiplier: 1, heatThreshold: 38, coldThreshold: 8 },
  { id: "pregnant", emoji: "🤰", label: "Pregnant", description: "Extra caution for air and UV exposure", aqiMultiplier: 0.7, uvMultiplier: 0.8, heatThreshold: 35, coldThreshold: 8 },
  { id: "elderly", emoji: "👴", label: "Elderly", description: "Heat stress and cold risk are elevated", aqiMultiplier: 0.7, uvMultiplier: 0.8, heatThreshold: 35, coldThreshold: 10 },
  { id: "child", emoji: "👶", label: "Child", description: "Children need stricter AQI thresholds", aqiMultiplier: 0.65, uvMultiplier: 0.7, heatThreshold: 33, coldThreshold: 10 },
  { id: "athlete", emoji: "🏃", label: "Athlete", description: "Exercise performance and breathing risk", aqiMultiplier: 0.8, uvMultiplier: 0.9, heatThreshold: 38, coldThreshold: 5 },
];

interface HealthProfileSelectorProps {
  onProfileChange: (profile: HealthProfile, config: ProfileConfig) => void;
  embedded?: boolean;
}

export function HealthProfileSelector({ onProfileChange, embedded = false }: HealthProfileSelectorProps) {
  const [expanded, setExpanded] = useState(false);
  const [selected, setSelected] = useState<HealthProfile>(() => {
    if (typeof window === "undefined") return "general";
    try {
      const saved = localStorage.getItem(STORAGE_KEY) as HealthProfile | null;
      return PROFILES.some((item) => item.id === saved) ? (saved as HealthProfile) : "general";
    } catch {
      return "general";
    }
  });

  useEffect(() => {
    const match = PROFILES.find((item) => item.id === selected) || PROFILES[0];
    onProfileChange(match.id, match);
  }, [onProfileChange, selected]);

  const current = useMemo(
    () => PROFILES.find((item) => item.id === selected) || PROFILES[0],
    [selected],
  );

  const applyProfile = () => {
    const config = PROFILES.find((item) => item.id === selected) || PROFILES[0];
    try {
      localStorage.setItem(STORAGE_KEY, config.id);
    } catch {
      // ignore storage failure
    }
    onProfileChange(config.id, config);
    setExpanded(false);
  };

  useEffect(() => {
    const openFromEvent = () => setExpanded(true);
    window.addEventListener("lifecheck:open-profile", openFromEvent);
    return () => window.removeEventListener("lifecheck:open-profile", openFromEvent);
  }, []);

  return (
    <div className={embedded ? "w-full" : "card"}>
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 text-sm">
          <UserCheck size={16} className="shrink-0 text-accent-primary" aria-hidden="true" />
          <p className="text-text-secondary">
            Sensitivity profile:{" "}
            <span className="font-semibold text-text-primary">{current.label}</span>
          </p>
        </div>
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((prev) => !prev)}
          className="inline-flex min-h-9 cursor-pointer items-center gap-1 rounded-lg border border-border-default bg-bg-secondary px-3 text-xs font-medium text-accent-primary transition-colors hover:border-accent-primary/50"
        >
          {expanded ? "Close" : "Change"}
          {expanded ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
        </button>
      </div>

      <AnimatePresence>
        {expanded && (
          <motion.div
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 6 }}
            transition={{ duration: 0.18 }}
            className="mt-4"
          >
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
              {PROFILES.map((profile) => {
                const isSelected = selected === profile.id;
                return (
                  <button
                    key={profile.id}
                    type="button"
                    aria-pressed={isSelected}
                    onClick={() => setSelected(profile.id)}
                    className={`min-h-20 cursor-pointer rounded-xl border p-3 text-left transition-colors ${
                      isSelected
                        ? "border-accent-primary bg-accent-primary/10"
                        : "border-border-default bg-bg-secondary/50 hover:border-border-light"
                    }`}
                  >
                    <p className="text-sm font-semibold text-text-primary">{profile.label}</p>
                    <p className="mt-1 text-xs leading-snug text-text-secondary">{profile.description}</p>
                  </button>
                );
              })}
            </div>
            <button type="button" onClick={applyProfile} className="btn-primary mt-4 w-full">
              Apply profile
            </button>
            <p className="mt-2 text-xs text-text-muted">Adjusts outdoor risk warnings to match your sensitivity.</p>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
