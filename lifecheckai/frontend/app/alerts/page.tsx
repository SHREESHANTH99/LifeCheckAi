"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";
import { useSafety } from "@/app/context/SafetyContext";
import { apiClient } from "@/lib/api/client";
import { formatForecastTime } from "@/lib/forecast";

const AlertFeed = z.object({
  active: z.array(z.object({
    id: z.string().nullish(), title: z.string().nullish(), message: z.string(),
    level: z.string(), city: z.string().nullish(), timestamp: z.string().nullish(),
    expires_at: z.string().nullish(), source: z.string(),
  })),
  official_available: z.boolean(),
  official_fetched_at: z.string().nullish(),
});

const severity: Record<string, { label: string; color: string }> = {
  critical: { label: "Critical", color: "text-danger" },
  high: { label: "High", color: "text-danger" },
  watch: { label: "Watch", color: "text-warning" },
  info: { label: "Information", color: "text-text-secondary" },
};

export default function AlertsPage() {
  const { state } = useSafety();
  const city = state.safetyData?.city;
  const region = state.safetyData?.water?.state;
  const [localOnly, setLocalOnly] = useState(false);
  const feed = useQuery({
    queryKey: ["alert-feed"],
    queryFn: async ({ signal }) => AlertFeed.parse(await apiClient<unknown>("/api/alerts/live", { signal })),
    refetchInterval: 60_000, staleTime: 60_000, retry: false,
  });
  const rows = (feed.data?.active ?? []).filter(alert => !localOnly || !city ||
    [city, region].some(label => label && alert.city?.toLowerCase().includes(label.toLowerCase())))
    .sort((a, b) => (b.timestamp ?? "").localeCompare(a.timestamp ?? ""));

  return (
    <div className="mx-auto max-w-4xl space-y-5 px-4 py-6 sm:px-8 sm:py-9">
      <header className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight">Environmental alerts</h1>
        <p className="text-text-secondary">Official bulletins and condition flags are listed by issue time.</p>
        <div className="flex flex-wrap gap-x-4 gap-y-2 text-sm">
          {city && <Link className="text-accent-primary underline" href={`/dashboard?city=${encodeURIComponent(city)}`}>Conditions in {city}</Link>}
          <Link className="text-accent-primary underline" href="/map">Community reports and satellite detections on the map</Link>
        </div>
      </header>
      {city && <label className="flex w-fit items-center gap-2 text-sm">
        <input type="checkbox" checked={localOnly} onChange={event => setLocalOnly(event.target.checked)} /> Only bulletins tagged for {city} or its state
      </label>}
      {feed.isPending && <p role="status">Loading alerts…</p>}
      {feed.isError && <p role="status" className="text-warning">
        {feed.data ? "Alert refresh failed. Showing the last response." : "Alert feed unavailable."}{" "}
        <button type="button" className="underline" onClick={() => void feed.refetch()}>Try again</button>
      </p>}
      {feed.data && !feed.data.official_available && <p role="status" className="text-warning">Official bulletin feed unavailable.</p>}
      {feed.data?.official_fetched_at && <p className="text-xs text-text-secondary">
        Official feed fetched {formatForecastTime(feed.data.official_fetched_at, "Asia/Kolkata", true)} IST
      </p>}
      {feed.data?.official_available && !rows.length && <p className="rounded-xl border border-border-default p-4">
        {localOnly ? "No returned alerts match this city or state." : "No active alerts were returned."}
      </p>}
      {!!rows.length && <ol className="divide-y divide-border-default border-y border-border-default">
        {rows.map((alert, index) => {
          const status = severity[alert.level] ?? { label: alert.level || "Severity unavailable", color: "text-text-secondary" };
          return <li key={alert.id ?? `${alert.source}:${alert.timestamp}:${index}`} className="space-y-1 py-4">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-text-secondary">
              <span className={`font-semibold ${status.color}`}>{status.label}</span>
              <span>{alert.source}</span><span>{alert.city || "Area not supplied"}</span>
              <span>{alert.timestamp ? `Issued ${formatForecastTime(alert.timestamp, "Asia/Kolkata", true)} IST` : "Issue time unavailable"}</span>
            </div>
            <h2 className="break-words font-semibold">{alert.title || alert.message}</h2>
            {alert.title && alert.title !== alert.message && <p className="break-words text-sm leading-relaxed text-text-secondary">{alert.message}</p>}
            {alert.expires_at && <p className="text-xs text-text-secondary">Expires {formatForecastTime(alert.expires_at, "Asia/Kolkata", true)} IST</p>}
          </li>;
        })}
      </ol>}
    </div>
  );
}
