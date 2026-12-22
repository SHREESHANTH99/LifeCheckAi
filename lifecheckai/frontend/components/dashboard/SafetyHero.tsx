"use client";

import { motion, type Variants } from "framer-motion";
import { Clock, AlertCircle } from "lucide-react";
import type { SafetyData } from "@/types";
import { formatForecastTime } from "@/lib/forecast";
import { StatusBadge } from "@/components/ui/StatusBadge";

const verdicts = {
  SAFE: {
    label: "No elevated risk in available readings",
    short: "Safe",
    accentBar: "border-l-safe",
    guidance: "Current outdoor readings look comfortable for routine activities.",
  },
  CAUTION: {
    label: "Caution advised",
    short: "Caution",
    accentBar: "border-l-warning",
    guidance: "Sensitive groups should limit prolonged outdoor exertion and monitor hourly changes.",
  },
  UNSAFE: {
    label: "Elevated outdoor risk",
    short: "Elevated risk",
    accentBar: "border-l-danger",
    guidance: "Limit strenuous outdoor activity, consider an N95 mask if air quality is poor, and check the hourly window below.",
  },
  UNKNOWN: {
    label: "Outdoor assessment unavailable",
    short: "Unavailable",
    accentBar: "border-l-border-light",
    guidance: "Not enough live measurements were returned to score outdoor risk.",
  },
};

export function SafetyHero({
  data,
  variants,
}: {
  data: SafetyData;
  variants?: Variants;
}) {
  const verdict = verdicts[data.overall.verdict] ?? verdicts.UNKNOWN;
  const advice = data.air_quality.advice || data.weather.advice || verdict.guidance;

  return (
    <motion.header
      variants={variants}
      className={`rounded-card border border-border-default border-l-4 ${verdict.accentBar} bg-bg-card p-5 shadow-card sm:p-6`}
    >
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 space-y-2">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="break-words text-3xl font-semibold tracking-tight text-text-primary sm:text-4xl">
              {data.city}
            </h1>
            <StatusBadge status={data.overall.verdict} label={verdict.label} />
          </div>
          <p className="text-sm text-text-secondary">
            {data.formatted_address}
            {data.geocoding?.source === "city_catalog" ? " · City centre reference" : ""}
          </p>
        </div>

        {data.assembled_at && (
          <div className="inline-flex shrink-0 items-center gap-1.5 self-start rounded-lg border border-border-default bg-bg-secondary/70 px-3 py-1.5 text-xs text-text-secondary">
            <Clock size={13} className="text-accent-primary" aria-hidden="true" />
            <span>
              Updated {formatForecastTime(data.assembled_at, "Asia/Kolkata", true)} IST
              {data.cache_hit ? " · Cached" : ""}
            </span>
          </div>
        )}
      </div>

      <div className="mt-4 border-t border-border-default pt-4">
        <p className="max-w-3xl text-sm leading-relaxed text-text-primary">
          {data.overall.summary}
          {advice && advice !== data.overall.summary ? ` ${advice}` : ""}
        </p>
        {data.data_incomplete && (
          <p className="mt-2.5 inline-flex items-center gap-1.5 text-xs text-warning">
            <AlertCircle size={13} aria-hidden="true" />
            {data.missing_signals?.length
              ? `Missing readings: ${data.missing_signals.join(", ")}`
              : "Some environmental readings are currently unavailable."}
          </p>
        )}
      </div>
    </motion.header>
  );
}
