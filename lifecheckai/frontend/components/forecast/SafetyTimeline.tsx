"use client";

import { useEffect, useMemo, useState } from "react";
import { motion } from "framer-motion";
import { Clock3, CheckCircle, AlertTriangle, XCircle } from "lucide-react";
import type { SafetyData } from "@/types";
import { generateForecast, getTrendSummary } from "@/lib/forecast";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";

type Verdict = "SAFE" | "CAUTION" | "UNSAFE";

interface ForecastReading {
  time: string;
  aqi: number | null;
  temperature: number | null;
  verdict: Verdict;
  advice: string;
}

interface LiveForecast {
  timezone: string;
  hours: ForecastReading[];
  safe_activity_window: { start: string; end: string; verdict: Verdict } | null;
}

function localForecastTime(time: string, includeDate = false) {
  const localTime = new Date(`${time}Z`);
  return localTime.toLocaleString("en-IN", {
    ...(includeDate ? { day: "numeric", month: "short" } : {}),
    hour: "numeric",
    minute: "2-digit",
    timeZone: "UTC",
  });
}

interface SafetyTimelineProps {
  currentData: SafetyData;
}

export function SafetyTimeline({ currentData }: SafetyTimelineProps) {
  const [selectedHour, setSelectedHour] = useState(0);
  const [result, setResult] = useState<{ location: string; forecast: LiveForecast | null }>();
  const lat = currentData.coordinates?.lat;
  const lon = currentData.coordinates?.lon;
  const location = `${lat},${lon}`;
  const current = result?.location === location ? result : undefined;
  const live = current?.forecast;
  const offline = current?.forecast === null;

  useEffect(() => {
    if (lat == null || lon == null) return;
    const controller = new AbortController();
    const query = new URLSearchParams({ lat: String(lat), lon: String(lon), profile: "general" });
    const refresh = async () => {
      try {
        const response = await fetch(`${API_BASE}/api/forecast?${query}`, { signal: controller.signal });
        if (!response.ok) throw new Error("Forecast unavailable");
        const forecast: LiveForecast = await response.json();
        if (!Array.isArray(forecast.hours) || forecast.hours.length === 0) throw new Error("Empty forecast");
        if (!controller.signal.aborted) setResult({ location, forecast });
      } catch {
        if (!controller.signal.aborted) setResult({ location, forecast: null });
      }
    };

    setSelectedHour(0);
    void refresh();
    const timer = window.setInterval(refresh, 300_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [lat, lon, location]);

  const estimate = useMemo(() => offline ? generateForecast(currentData) : [], [offline, currentData]);
  const best = live?.safe_activity_window;
  const forecast = live
    ? live.hours.slice(0, 7).map((hour) => ({
        ...hour,
        label: localForecastTime(hour.time),
        bestWindow: !!best && hour.time >= best.start && hour.time < best.end,
      }))
    : estimate;
  const selected = forecast[selectedHour] || forecast[0];

  return (
    <div className="card">
      <div className="flex items-center gap-3 mb-5 border-b border-border-default pb-4">
        <h3 className="font-family-grotesk text-lg font-semibold text-text-primary inline-flex items-center gap-2">
          <Clock3 size={18} className="text-accent-primary" /> 6-Hour Safety Forecast
        </h3>
        {(live || offline) && (
          <span className="text-[10px] border border-accent-purple/30 bg-accent-purple/10 text-accent-purple px-2 py-0.5 rounded-full font-semibold uppercase tracking-wider">
            {offline ? "Estimated Offline Fallback" : "Open-Meteo"}
          </span>
        )}
      </div>

      {!current && (
        <p role="status" className="text-sm text-text-secondary">
          {lat == null || lon == null ? "Choose a location to view its forecast." : "Loading forecast…"}
        </p>
      )}

      {live && (
        <div className="mb-4 rounded-xl border border-accent-primary/30 bg-accent-primary/5 p-3 text-sm">
          {best ? (
            <p>
              <strong>Lowest-risk 2-hour window</strong>{" "}
              {localForecastTime(best.start, true)} – {localForecastTime(best.end)} ({live.timezone}) · {best.verdict}
            </p>
          ) : (
            <p>A two-hour daytime window could not be estimated.</p>
          )}
        </div>
      )}

      <div className="grid grid-cols-7 gap-2">
        {forecast.map((hour, idx) => {
          const barColor =
            hour.verdict === "SAFE" ? "bg-safe" : hour.verdict === "CAUTION" ? "bg-warning" : "bg-danger";
            
          const Icon = hour.verdict === "SAFE" ? CheckCircle : hour.verdict === "CAUTION" ? AlertTriangle : XCircle;
          const iconColor = hour.verdict === "SAFE" ? "text-safe" : hour.verdict === "CAUTION" ? "text-warning" : "text-danger";

          return (
            <button
              key={`${idx}-${hour.label}`}
              onClick={() => setSelectedHour(idx)}
              className={`rounded-xl border p-2 min-h-28 flex flex-col items-center justify-between transition-all cursor-pointer ${
                hour.bestWindow
                  ? "border-accent-primary shadow-[0_0_15px_rgba(255,255,255,0.15)] bg-accent-primary/5"
                  : idx === selectedHour
                  ? "border-accent-blue bg-accent-blue/10"
                  : "border-border-default bg-bg-secondary/40 hover:border-border-light"
              }`}
            >
              <div className={`flex items-center justify-center w-6 h-6 rounded-full bg-bg-card border border-border-default ${iconColor}`}>
                 <Icon size={12} />
              </div>
              <div className="h-14 w-4 rounded bg-border-default/40 flex items-end overflow-hidden mt-2">
                <motion.span
                  className={`w-full ${barColor}`}
                  initial={{ height: 0 }}
                  animate={{ height: `${hour.aqi == null ? 0 : Math.max(15, Math.min(100, (hour.aqi / 500) * 100))}%` }}
                />
              </div>
              <div className="text-center mt-2">
                <p className="text-[10px] text-text-muted font-medium">{hour.label}</p>
                <p className="text-xs font-bold text-text-primary">
                  {hour.temperature == null ? "—" : `${Math.round(hour.temperature)}°`}
                </p>
                {hour.bestWindow && <p className="text-[9px] text-accent-primary font-bold uppercase tracking-wider mt-1">Best</p>}
              </div>
            </button>
          );
        })}
      </div>

      {selected && (
        <div className="mt-4 rounded-xl border border-border-default bg-bg-secondary/40 p-3 text-sm">
          <p className="text-text-primary font-medium mb-1">{selected.label} Snapshot</p>
          <p className="text-text-secondary text-xs">
            {live ? "PM AQI estimate" : "AQI"} {selected.aqi ?? "—"} | Temp{" "}
            {selected.temperature == null ? "—" : `${selected.temperature}°C`} | Risk {selected.verdict} | {selected.advice}
          </p>
        </div>
      )}

      {offline && (
        <div className="mt-3 rounded-xl border border-border-default bg-bg-secondary/30 p-3 text-sm text-text-secondary">
          {getTrendSummary(estimate)}
        </div>
      )}
      {live && (
        <p className="mt-3 text-xs text-text-muted">
          Weather and air quality forecast from <a className="underline" href="https://open-meteo.com/">Open-Meteo</a>{" "}
          and <a className="underline" href="https://atmosphere.copernicus.eu/">Copernicus CAMS</a>.
        </p>
      )}
    </div>
  );
}
