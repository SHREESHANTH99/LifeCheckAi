"use client";

import { motion, type Variants } from "framer-motion";
import type { SafetyData } from "@/types";
import { formatForecastTime } from "@/lib/forecast";

const sources: Record<string, string> = { google: "Google", open_meteo: "Open-Meteo", openaq_v3: "OpenAQ v3" };

function evidence(reading: SafetyData["air_quality"] | SafetyData["weather"]) {
  const time = reading.observed_at ?? reading.model_valid_at ?? reading.fetched_at;
  const kind = reading.observed_at ? "Observed" : reading.model_valid_at ? "Model valid" : "Fetched";
  return [reading.source ? sources[reading.source] ?? reading.source : null,
    time ? `${kind} ${formatForecastTime(time, "Asia/Kolkata", true)} IST` : null].filter(Boolean).join(" · ");
}

export function MetricRail({ data, variants }: { data: SafetyData; variants?: Variants }) {
  const { air_quality: air, weather, pollen } = data;
  const basis = air.aqi_basis === "ind_cpcb" ? "CPCB National AQI"
    : air.aqi_basis === "particulate_estimate" ? "Particulate-based AQI estimate" : "Air quality index";
  return (
    <motion.section variants={variants} className="grid min-w-0 gap-4 rounded-xl border border-border-default p-4 sm:grid-cols-2 lg:grid-cols-4" aria-label="Available environmental readings">
      <div>
        <h2 className="text-sm font-medium text-text-secondary">{basis}</h2>
        <p className="mt-1 text-2xl font-semibold tabular-nums">{air.aqi ?? "Unavailable"}</p>
        {air.aqi != null && <p className="mt-1 text-sm">{air.category}{air.dominant_pollutant && air.dominant_pollutant !== "Unknown" ? ` · ${air.dominant_pollutant.toUpperCase()}` : ""}</p>}
        {air.station_name && <p className="mt-1 text-xs text-text-secondary">{air.station_name}{air.station_distance_km == null ? "" : ` · ${air.station_distance_km} km away`}</p>}
        <p className="mt-1 text-xs text-text-secondary">{evidence(air)}</p>
      </div>
      <div>
        <h2 className="text-sm font-medium text-text-secondary">Temperature</h2>
        <p className="mt-1 text-2xl font-semibold tabular-nums">{weather.temp_celsius == null ? "Unavailable" : `${weather.temp_celsius} °C`}</p>
        {weather.condition !== "Unknown" && <p className="mt-1 text-sm">{weather.condition}</p>}
        <p className="mt-1 text-xs text-text-secondary">{evidence(weather)}</p>
      </div>
      <div>
        <h2 className="text-sm font-medium text-text-secondary">Pollen forecast</h2>
        <p className="mt-1 text-2xl font-semibold">{pollen.level === "Unknown" ? "Unavailable" : pollen.level === "None" ? "Reported zero" : pollen.level}</p>
        {pollen.advice && <p className="mt-1 text-xs text-text-secondary">{pollen.advice}</p>}
        {pollen.source && <p className="mt-1 text-xs text-text-secondary">{sources[pollen.source] ?? pollen.source}</p>}
      </div>
      <div>
        <h2 className="text-sm font-medium text-text-secondary">UV index</h2>
        <p className="mt-1 text-2xl font-semibold tabular-nums">{weather.uv_index ?? "Unavailable"}</p>
      </div>
    </motion.section>
  );
}
