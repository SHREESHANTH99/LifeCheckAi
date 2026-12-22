"use client";

import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Bell, CheckCircle2, Clock, RefreshCw } from "lucide-react";
import { z } from "zod";
import { useSafety } from "@/app/context/SafetyContext";
import { apiClient } from "@/lib/api/client";
import { formatForecastTime } from "@/lib/forecast";

const AlertFeed = z.object({
  active: z.array(
    z.object({
      id: z.string().nullish(),
      title: z.string().nullish(),
      message: z.string(),
      level: z.string(),
      city: z.string().nullish(),
      timestamp: z.string().nullish(),
      expires_at: z.string().nullish(),
      source: z.string(),
    }),
  ),
  official_available: z.boolean(),
  official_fetched_at: z.string().nullish(),
});

const severity: Record<string, { label: string; badge: string }> = {
  critical: { label: "Critical", badge: "border-danger/35 bg-danger/10 text-danger" },
  high: { label: "High", badge: "border-danger/35 bg-danger/10 text-danger" },
  watch: { label: "Watch", badge: "border-warning/35 bg-warning/10 text-warning" },
  info: { label: "Information", badge: "border-border-default bg-bg-secondary text-text-secondary" },
};

function AlertsContent() {
  const params = useSearchParams();
  const { state } = useSafety();
  const requestedCity = params.get("city")?.trim() || undefined;
  const city = requestedCity ?? state.safetyData?.city;
  const region = !requestedCity || requestedCity.toLowerCase() === state.safetyData?.city?.toLowerCase()
    ? state.safetyData?.water?.state
    : undefined;
  const [localOnly, setLocalOnly] = useState(false);
  const [levelFilter, setLevelFilter] = useState<string>("all");

  const feed = useQuery({
    queryKey: ["alert-feed"],
    queryFn: async ({ signal }) => AlertFeed.parse(await apiClient<unknown>("/api/alerts/live", { signal })),
    refetchInterval: 60_000,
    staleTime: 60_000,
    retry: false,
  });

  const scopedRows = (feed.data?.active ?? [])
    .filter(
      (alert) =>
        !localOnly ||
        !city ||
        [city, region].some((label) => label && alert.city?.toLowerCase().includes(label.toLowerCase())),
    )
    .sort((a, b) => (b.timestamp ?? "").localeCompare(a.timestamp ?? ""));

  const levelCounts = scopedRows.reduce<Record<string, number>>((acc, item) => {
    const key = severity[item.level] ? item.level : "info";
    acc[key] = (acc[key] ?? 0) + 1;
    return acc;
  }, {});

  const rows = levelFilter === "all" ? scopedRows : scopedRows.filter((item) => item.level === levelFilter);

  return (
    <div className="mx-auto max-w-4xl space-y-6 px-4 py-6 sm:px-8 sm:py-9">
      <header className="space-y-2.5">
        <p className="inline-flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-accent-primary">
          <Bell size={14} aria-hidden="true" />
          NDMA SACHET &amp; Local Condition Flags
        </p>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-3xl font-semibold tracking-tight text-text-primary">Environmental alerts</h1>
            <p className="mt-1 text-sm text-text-secondary">
              Official government bulletins and automated condition flags ordered by issue time.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void feed.refetch()}
            disabled={feed.isFetching}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-border-default bg-bg-card px-3 py-2 text-xs font-medium text-text-secondary transition-colors hover:border-border-light hover:text-text-primary disabled:opacity-50"
          >
            <RefreshCw size={13} className={feed.isFetching ? "animate-spin text-accent-primary" : ""} aria-hidden="true" />
            Refresh
          </button>
        </div>

        <div className="flex flex-wrap gap-2 pt-1 text-xs font-medium">
          {city && (
            <Link
              className="rounded-lg border border-border-default bg-bg-card px-3 py-1.5 text-accent-primary transition-colors hover:border-accent-primary/50"
              href={`/dashboard?city=${encodeURIComponent(city)}`}
            >
              Conditions in {city}
            </Link>
          )}
          <Link
            className="rounded-lg border border-border-default bg-bg-card px-3 py-1.5 text-text-secondary transition-colors hover:border-border-light hover:text-text-primary"
            href={city ? `/map?city=${encodeURIComponent(city)}` : "/map"}
          >
            Community reports &amp; satellite detections on map
          </Link>
        </div>
      </header>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-border-default bg-bg-card px-4 py-3 text-xs">
        {city ? (
          <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-text-primary">
            <input
              type="checkbox"
              checked={localOnly}
              onChange={(event) => setLocalOnly(event.target.checked)}
              className="h-4 w-4 accent-accent-primary"
            />
            Only show alerts matching {city}
            {region ? ` or ${region}` : ""}
          </label>
        ) : (
          <span className="text-text-secondary">Showing all active India-wide bulletins and local condition flags.</span>
        )}
        {feed.data?.official_fetched_at && (
          <span className="inline-flex items-center gap-1.5 text-text-muted">
            <Clock size={12} className="text-accent-primary" aria-hidden="true" />
            Feed checked {formatForecastTime(feed.data.official_fetched_at, "Asia/Kolkata", true)} IST
          </span>
        )}
      </div>

      {feed.isPending && (
        <div role="status" className="space-y-3">
          <p className="text-sm text-text-secondary">Loading alerts…</p>
          {[0, 1].map((i) => (
            <div key={i} className="h-24 animate-pulse rounded-card border border-border-default bg-bg-card" />
          ))}
        </div>
      )}

      {feed.isError && (
        <p role="status" className="rounded-card border border-warning/35 bg-warning/10 p-4 text-sm text-warning">
          {feed.data ? "Alert refresh failed. Showing the last response." : "Alert feed unavailable."}{" "}
          <button type="button" className="font-semibold underline" onClick={() => void feed.refetch()}>
            Try again
          </button>
        </p>
      )}

      {feed.data && !feed.data.official_available && (
        <p role="status" className="rounded-card border border-warning/35 bg-warning/10 p-4 text-sm text-warning">
          Official NDMA SACHET bulletin feed is temporarily unavailable; local condition flags remain active.
        </p>
      )}

      {feed.data?.official_available && !rows.length && (
        <div className="flex items-start gap-3 rounded-card border border-border-default bg-bg-card p-5 shadow-card">
          <CheckCircle2 size={19} className="mt-0.5 shrink-0 text-safe" aria-hidden="true" />
          <div>
            <p className="font-medium text-text-primary">
              {localOnly ? `No active alerts match ${city}` : "No active environmental alerts"}
            </p>
            <p className="mt-1 text-sm text-text-secondary">
              {localOnly
                ? "Uncheck the filter above to review India-wide bulletins, or check live conditions on the dashboard."
                : "Neither the official bulletin feed nor monitored conditions currently report active alerts."}
            </p>
          </div>
        </div>
      )}

      {scopedRows.length > 0 && (
        <section
          aria-label="Alert severity breakdown"
          className="space-y-3 rounded-card border border-border-default bg-bg-card p-4 shadow-card"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-semibold uppercase tracking-wider text-text-secondary">
              Severity distribution ({scopedRows.length} active)
            </span>
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter alerts by severity">
              {(["all", "critical", "high", "watch", "info"] as const).map((lvl) => {
                const count = lvl === "all" ? scopedRows.length : levelCounts[lvl] ?? 0;
                if (lvl !== "all" && count === 0) return null;
                return (
                  <button
                    key={lvl}
                    type="button"
                    aria-pressed={levelFilter === lvl}
                    onClick={() => setLevelFilter(lvl)}
                    className={`cursor-pointer rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize transition-colors ${
                      levelFilter === lvl
                        ? "border-accent-primary/60 bg-accent-primary/15 text-accent-primary"
                        : "border-border-default bg-bg-secondary text-text-secondary hover:text-text-primary"
                    }`}
                  >
                    {lvl} ({count})
                  </button>
                );
              })}
            </div>
          </div>
          <div className="flex h-2 w-full overflow-hidden rounded-full bg-bg-secondary" aria-hidden="true">
            {([
              ["critical", "bg-danger"],
              ["high", "bg-danger/70"],
              ["watch", "bg-warning"],
              ["info", "bg-accent-primary/65"],
            ] as const).map(([lvl, color]) => {
              const count = levelCounts[lvl] ?? 0;
              if (!count) return null;
              return <div key={lvl} className={color} style={{ width: `${(count / scopedRows.length) * 100}%` }} />;
            })}
          </div>
        </section>
      )}

      {!!rows.length && (
        <ol className="space-y-3">
          {rows.map((alert, index) => {
            const status = severity[alert.level] ?? {
              label: alert.level || "Severity unavailable",
              badge: "border-border-default bg-bg-secondary text-text-secondary",
            };
            return (
              <li
                key={alert.id ?? `${alert.source}:${alert.timestamp}:${index}`}
                className="space-y-2 rounded-card border border-border-default bg-bg-card p-5 shadow-card"
              >
                <div className="flex flex-wrap items-center gap-2 text-xs text-text-secondary">
                  <span className={`rounded-full border px-2.5 py-0.5 font-semibold ${status.badge}`}>
                    {status.label}
                  </span>
                  <span className="font-medium text-text-primary">{alert.source}</span>
                  <span aria-hidden="true" className="text-border-light">·</span>
                  <span>{alert.city || "Area not supplied"}</span>
                  <span aria-hidden="true" className="text-border-light">·</span>
                  <span>
                    {alert.timestamp
                      ? `Issued ${formatForecastTime(alert.timestamp, "Asia/Kolkata", true)} IST`
                      : "Issue time unavailable"}
                  </span>
                </div>
                <h2 className="break-words text-base font-semibold text-text-primary">{alert.title || alert.message}</h2>
                {alert.title && alert.title !== alert.message && (
                  <p className="break-words text-sm leading-relaxed text-text-secondary">{alert.message}</p>
                )}
                {alert.expires_at && (
                  <p className="text-xs text-text-muted">
                    Expires {formatForecastTime(alert.expires_at, "Asia/Kolkata", true)} IST
                  </p>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

export default function AlertsPage() {
  return (
    <Suspense fallback={<p role="status" className="mx-auto max-w-4xl p-8 text-sm text-text-secondary">Loading alerts…</p>}>
      <AlertsContent />
    </Suspense>
  );
}
