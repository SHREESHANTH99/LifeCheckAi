"use client";

import { useQuery } from "@tanstack/react-query";
import { Clock, Sparkles } from "lucide-react";
import type { SafetyData } from "@/types";
import { fetchForecast, formatForecastTime } from "@/lib/forecast";

function aqiBarStyle(aqi: number | null) {
  if (aqi == null) return { bar: "bg-border-light", text: "text-text-secondary", width: 0 };
  const width = Math.min(100, Math.max(6, Math.round((aqi / 500) * 100)));
  if (aqi <= 100) return { bar: "bg-safe", text: "text-safe", width };
  if (aqi <= 200) return { bar: "bg-warning", text: "text-warning", width };
  return { bar: "bg-danger", text: "text-danger", width };
}

export function SafetyTimeline({ currentData }: { currentData: SafetyData }) {
  const lat = currentData.coordinates?.lat;
  const lon = currentData.coordinates?.lon;
  const query = useQuery({
    queryKey: ["forecast", currentData.city, lat, lon],
    queryFn: ({ signal }) => fetchForecast(lat!, lon!, signal),
    enabled: lat != null && lon != null,
    staleTime: 5 * 60_000,
    refetchInterval: 5 * 60_000,
    retry: false,
  });
  const forecast = query.data;
  const best = query.isError ? null : forecast?.safe_activity_window;
  const unavailable = lat == null || lon == null || query.isError;

  return (
    <section
      aria-labelledby="forecast-heading"
      className="rounded-card border border-border-default bg-bg-card p-5 shadow-card sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 id="forecast-heading" className="flex items-center gap-2 text-lg font-semibold text-text-primary">
            <Clock size={17} className="text-accent-primary" aria-hidden="true" />
            Hourly forecast
          </h2>
          {forecast && (
            <p className="mt-1 text-xs text-text-secondary">
              Open-Meteo and Copernicus CAMS · {forecast.timezone}
              {forecast.bias_corrected
                ? forecast.correction_scope === "pan_india"
                  ? " · Pan-India PM₂.₅ bias correction applied"
                  : " · PM₂.₅ bias correction applied"
                : ""}
            </p>
          )}
        </div>
      </div>

      {!forecast ? (
        <p role="status" className="mt-3 text-sm text-text-secondary">
          {unavailable ? `Forecast unavailable for ${currentData.city}.` : `Loading forecast for ${currentData.city}…`}
        </p>
      ) : (
        <>
          {query.isError && (
            <p role="status" className="mt-3 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
              Refresh failed. Showing forecast fetched{" "}
              {formatForecastTime(forecast.fetched_at ?? new Date(query.dataUpdatedAt).toISOString(), forecast.timezone, true)}.
            </p>
          )}

          {best && (
            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-accent-primary/30 bg-accent-primary/10 px-4 py-3 text-sm">
              <div className="flex items-center gap-2 text-text-primary">
                <Sparkles size={15} className="shrink-0 text-accent-primary" aria-hidden="true" />
                <span className="font-medium">Lowest-risk window:</span>
                <span className="font-mono text-xs sm:text-sm">
                  {formatForecastTime(best.start, forecast.timezone, true)} –{" "}
                  {formatForecastTime(best.end, forecast.timezone, true)}
                </span>
              </div>
              <span className="rounded-full border border-accent-primary/40 bg-bg-card px-2.5 py-0.5 text-xs font-semibold text-accent-primary">
                {best.verdict}
              </span>
            </div>
          )}

          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[440px] text-left text-sm tabular-nums">
              <thead className="border-b border-border-default text-xs uppercase tracking-wider text-text-muted">
                <tr>
                  <th scope="col" className="py-2.5 pr-4 font-medium">Local time</th>
                  <th scope="col" className="py-2.5 pr-4 font-medium">PM AQI estimate</th>
                  <th scope="col" className="py-2.5 pr-4 font-medium">Outlook</th>
                  <th scope="col" className="py-2.5 text-right font-medium">Temperature</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-default">
                {forecast.hours.slice(0, 10).map((hour) => {
                  const style = aqiBarStyle(hour.aqi);
                  return (
                    <tr key={hour.time} className="transition-colors hover:bg-bg-card-hover/60">
                      <th scope="row" className="py-2.5 pr-4 font-mono text-xs font-normal text-text-primary sm:text-sm">
                        {formatForecastTime(hour.time, forecast.timezone, true)}
                      </th>
                      <td className="py-2.5 pr-4">
                        <div className="flex items-center gap-3">
                          <span className={`w-10 font-mono text-sm font-semibold ${style.text}`}>
                            {hour.aqi ?? "—"}
                          </span>
                          {hour.aqi != null && (
                            <div className="hidden h-1.5 w-24 overflow-hidden rounded-full bg-bg-secondary sm:block" aria-hidden="true">
                              <div className={`h-full rounded-full ${style.bar}`} style={{ width: `${style.width}%` }} />
                            </div>
                          )}
                        </div>
                      </td>
                      <td className="py-2.5 pr-4 text-xs sm:text-sm">
                        <span
                          className={`inline-block rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                            hour.verdict === "SAFE"
                              ? "border-safe/35 bg-safe/10 text-safe"
                              : hour.verdict === "CAUTION"
                              ? "border-warning/35 bg-warning/10 text-warning"
                              : "border-danger/35 bg-danger/10 text-danger"
                          }`}
                        >
                          {hour.verdict === "SAFE" ? "Safe" : hour.verdict === "CAUTION" ? "Caution" : "Unsafe"}
                        </span>
                      </td>
                      <td className="py-2.5 text-right font-mono text-text-primary">
                        {hour.temperature == null ? "Unavailable" : `${hour.temperature} °C`}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
