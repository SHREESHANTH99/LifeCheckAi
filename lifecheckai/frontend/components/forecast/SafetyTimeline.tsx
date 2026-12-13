"use client";

import { useQuery } from "@tanstack/react-query";
import type { SafetyData } from "@/types";
import { fetchForecast, formatForecastTime } from "@/lib/forecast";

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
    <section aria-labelledby="forecast-heading" className="rounded-xl border border-border-default p-4 sm:p-5">
      <h2 id="forecast-heading" className="text-lg font-semibold">Hourly forecast</h2>
      {!forecast ? (
        <p role="status" className="mt-2 text-sm text-text-secondary">
          {unavailable ? `Forecast unavailable for ${currentData.city}.` : `Loading forecast for ${currentData.city}…`}
        </p>
      ) : (
        <>
          <p className="mt-1 text-sm text-text-secondary">
            Open-Meteo and Copernicus CAMS · {forecast.timezone}
            {forecast.bias_corrected ? " · PM₂.₅ bias correction applied to available hours" : ""}
          </p>
          {query.isError && (
            <p role="status" className="mt-2 text-sm text-warning">
              Refresh failed. Showing the forecast fetched {formatForecastTime(
                forecast.fetched_at ?? new Date(query.dataUpdatedAt).toISOString(), forecast.timezone, true,
              )}.
            </p>
          )}
          {best && (
            <p className="mt-3 border-l-2 border-accent-primary pl-3 text-sm">
              Lowest-risk window · {formatForecastTime(best.start, forecast.timezone, true)} –{" "}
              {formatForecastTime(best.end, forecast.timezone, true)} · {best.verdict}
            </p>
          )}
          <div className="mt-3">
            <table className="w-full table-fixed text-left text-sm tabular-nums">
              <thead className="text-text-secondary">
                <tr>
                  <th scope="col" className="py-2 font-medium">Local time</th>
                  <th scope="col" className="py-2 font-medium">PM AQI estimate</th>
                  <th scope="col" className="py-2 font-medium">Temperature</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-default">
                {forecast.hours.slice(0, 8).map(hour => (
                  <tr key={hour.time}>
                    <th scope="row" className="py-2 text-xs font-normal sm:text-sm">
                      {formatForecastTime(hour.time, forecast.timezone, true)}
                    </th>
                    <td className="py-2">{hour.aqi ?? "Unavailable"}</td>
                    <td className="py-2">{hour.temperature == null ? "Unavailable" : `${hour.temperature} °C`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
