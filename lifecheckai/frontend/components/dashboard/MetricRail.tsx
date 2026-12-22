"use client";

import { motion, type Variants } from "framer-motion";
import { Wind, Thermometer, Sun, Flower2 } from "lucide-react";
import type { SafetyData } from "@/types";
import { formatForecastTime } from "@/lib/forecast";

const sources: Record<string, string> = {
  google: "Google",
  open_meteo: "Open-Meteo",
  openaq_v3: "OpenAQ v3",
};

function evidence(reading: SafetyData["air_quality"] | SafetyData["weather"]) {
  const time = reading.observed_at ?? reading.model_valid_at ?? reading.fetched_at;
  const kind = reading.observed_at ? "Observed" : reading.model_valid_at ? "Model" : "Fetched";
  return [
    reading.source ? sources[reading.source] ?? reading.source : null,
    time ? `${kind} ${formatForecastTime(time, "Asia/Kolkata", true)} IST` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

function aqiTone(aqi: number | null) {
  if (aqi == null) return { text: "text-text-secondary", bar: "bg-border-light" };
  if (aqi <= 100) return { text: "text-safe", bar: "bg-safe" };
  if (aqi <= 200) return { text: "text-warning", bar: "bg-warning" };
  return { text: "text-danger", bar: "bg-danger" };
}

function uvCategory(uv: number | null | undefined) {
  if (uv == null) return null;
  if (uv < 3) return { label: "Low", color: "text-safe" };
  if (uv < 6) return { label: "Moderate", color: "text-warning" };
  if (uv < 8) return { label: "High", color: "text-warning" };
  if (uv < 11) return { label: "Very high", color: "text-danger" };
  return { label: "Extreme", color: "text-danger" };
}

export function MetricRail({ data, variants }: { data: SafetyData; variants?: Variants }) {
  const { air_quality: air, weather, pollen } = data;
  const basis =
    air.aqi_basis === "ind_cpcb"
      ? "CPCB National AQI"
      : air.aqi_basis === "particulate_estimate"
      ? "Particulate-based AQI estimate"
      : "Air quality index";
  const tone = aqiTone(air.aqi);
  const aqiPercent = air.aqi == null ? 0 : Math.min(100, Math.max(4, Math.round((air.aqi / 500) * 100)));
  const uv = uvCategory(weather.uv_index);
  const pollenUnavailable = pollen.level === "Unknown";

  return (
    <motion.section
      variants={variants}
      className="grid min-w-0 gap-4 sm:grid-cols-2 lg:grid-cols-4"
      aria-label="Available environmental readings"
    >
      {/* Air Quality */}
      <article className="flex flex-col justify-between rounded-card border border-border-default bg-bg-card p-5 shadow-card">
        <div>
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-xs font-medium uppercase tracking-wider text-text-secondary">{basis}</h2>
            <Wind size={16} className="shrink-0 text-accent-primary" aria-hidden="true" />
          </div>
          <div className="mt-3 flex items-baseline gap-2.5">
            <p className="font-mono text-3xl font-semibold tabular-nums text-text-primary">
              {air.aqi ?? "Unavailable"}
            </p>
            {air.aqi != null && (
              <span className={`text-sm font-semibold ${tone.text}`}>{air.category}</span>
            )}
          </div>
          {air.aqi != null && (
            <div className="mt-3">
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-bg-secondary" aria-hidden="true">
                <div className={`h-full rounded-full ${tone.bar}`} style={{ width: `${aqiPercent}%` }} />
              </div>
              <div className="mt-1 flex justify-between font-mono text-[10px] text-text-muted">
                <span>0 Good</span>
                <span>{air.dominant_pollutant && air.dominant_pollutant !== "Unknown" ? `Main: ${air.dominant_pollutant.toUpperCase()}` : "CPCB scale"}</span>
                <span>500</span>
              </div>
            </div>
          )}
        </div>
        <div className="mt-4 space-y-1 border-t border-border-default pt-3 text-xs text-text-secondary">
          {air.station_name && (
            <p className="truncate" title={air.station_name}>
              {air.station_name}
              {air.station_distance_km == null ? "" : ` · ${air.station_distance_km} km away`}
            </p>
          )}
          <p className="text-text-muted">{evidence(air) || "Source unavailable"}</p>
        </div>
      </article>

      {/* Temperature */}
      <article className="flex flex-col justify-between rounded-card border border-border-default bg-bg-card p-5 shadow-card">
        <div>
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-xs font-medium uppercase tracking-wider text-text-secondary">Temperature</h2>
            <Thermometer size={16} className="shrink-0 text-accent-primary" aria-hidden="true" />
          </div>
          <p className="mt-3 font-mono text-3xl font-semibold tabular-nums text-text-primary">
            {weather.temp_celsius == null ? "Unavailable" : `${weather.temp_celsius} °C`}
          </p>
          <p className="mt-1.5 text-sm text-text-primary">
            {weather.condition !== "Unknown" ? weather.condition : "Condition unavailable"}
          </p>
          {(weather.feels_like != null || weather.humidity_percent != null) && (
            <p className="mt-1.5 text-xs tabular-nums text-text-secondary">
              {[
                weather.feels_like != null ? `Feels like ${weather.feels_like} °C` : null,
                weather.humidity_percent != null ? `Humidity ${weather.humidity_percent}%` : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          )}
        </div>
        <p className="mt-4 border-t border-border-default pt-3 text-xs text-text-muted">
          {evidence(weather) || "Source unavailable"}
        </p>
      </article>

      {/* UV Index */}
      <article className="flex flex-col justify-between rounded-card border border-border-default bg-bg-card p-5 shadow-card">
        <div>
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-xs font-medium uppercase tracking-wider text-text-secondary">UV index</h2>
            <Sun size={16} className="shrink-0 text-accent-primary" aria-hidden="true" />
          </div>
          <div className="mt-3 flex items-baseline gap-2.5">
            <p className="font-mono text-3xl font-semibold tabular-nums text-text-primary">
              {weather.uv_index == null ? "Unavailable" : Number(weather.uv_index).toFixed(1)}
            </p>
            {uv && <span className={`text-sm font-semibold ${uv.color}`}>{uv.label}</span>}
          </div>
          <p className="mt-2 text-xs leading-relaxed text-text-secondary">
            {weather.uv_index == null
              ? "UV reading was not returned for this snapshot."
              : weather.uv_index >= 6
              ? "Use sunscreen, sunglasses, and shade during peak midday sun."
              : weather.uv_index >= 3
              ? "Moderate sun exposure; sunglasses and light protection advised."
              : "Low ultraviolet exposure right now."}
          </p>
        </div>
        <p className="mt-4 border-t border-border-default pt-3 text-xs text-text-muted">
          {weather.source ? sources[weather.source] ?? weather.source : "Solar forecast"}
        </p>
      </article>

      {/* Pollen */}
      <article className="flex flex-col justify-between rounded-card border border-border-default bg-bg-card/75 p-5 shadow-card">
        <div>
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-xs font-medium uppercase tracking-wider text-text-secondary">Pollen forecast</h2>
            <Flower2 size={16} className="shrink-0 text-text-muted" aria-hidden="true" />
          </div>
          <p
            className={`mt-3 font-semibold ${
              pollenUnavailable ? "text-lg text-text-secondary" : "text-2xl text-text-primary"
            }`}
          >
            {pollenUnavailable ? "Unavailable" : pollen.level === "None" ? "Reported zero" : pollen.level}
          </p>
          {pollen.advice && (
            <p className="mt-2 text-xs leading-relaxed text-text-secondary">{pollen.advice}</p>
          )}
        </div>
        <p className="mt-4 border-t border-border-default pt-3 text-xs text-text-muted">
          {pollen.source ? sources[pollen.source] ?? pollen.source : "No verified Indian pollen feed"}
        </p>
      </article>
    </motion.section>
  );
}
