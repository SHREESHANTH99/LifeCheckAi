"use client";

import { motion, type Variants } from "framer-motion";
import type { SafetyData } from "@/types";
import { formatForecastTime } from "@/lib/forecast";

const verdicts = {
  SAFE: { label: "No elevated risk in available readings", color: "text-safe" },
  CAUTION: { label: "Caution advised", color: "text-warning" },
  UNSAFE: { label: "Elevated outdoor risk", color: "text-danger" },
  UNKNOWN: { label: "Outdoor assessment unavailable", color: "text-text-secondary" },
};

export function SafetyHero({ data, variants }: {
  data: SafetyData;
  variants?: Variants;
}) {
  const verdict = verdicts[data.overall.verdict] ?? verdicts.UNKNOWN;
  return (
    <motion.header variants={variants} className="space-y-2">
      <h1 className="break-words text-3xl font-semibold tracking-tight sm:text-4xl">{data.city}</h1>
      <p className="text-sm text-text-secondary">{data.formatted_address}
        {data.geocoding?.source === "city_catalog" ? " · City centre reference" : ""}
        {data.assembled_at ? ` · Snapshot assembled ${formatForecastTime(data.assembled_at, "Asia/Kolkata", true)} IST` : ""}
        {data.cache_hit ? " · Cached snapshot" : ""}
      </p>
      <p className={`text-sm font-semibold ${verdict.color}`}>{verdict.label}</p>
      <p className="max-w-prose text-sm text-text-secondary">{data.overall.summary}</p>
      {data.data_incomplete && <p className="text-sm text-warning">
        {data.missing_signals?.length ? `Missing readings · ${data.missing_signals.join(", ")}` : "Some readings are missing."}
      </p>}
    </motion.header>
  );
}
