"use client";

import { motion, type Variants } from "framer-motion";
import { DropdownMenu } from "@/components/ui/DropdownMenu";
import { Radar, Plus, X, SlidersHorizontal } from "lucide-react";

export interface MonitoredCitySnapshot {
  city: string;
  verdict: "SAFE" | "CAUTION" | "UNSAFE" | "UNKNOWN";
  summary: string;
  aqi: number | null;
  temp: number | null;
  humidity: number | null;
  pollenLevel: string;
  source: string;
  updatedAt: number;
}

export type MonitoredSortMode = "risk" | "aqi" | "name";

interface MonitoredCityGridProps {
  entries: MonitoredCitySnapshot[];
  onSearch: (city: string) => void;
  onAdd: (city: string) => void;
  onRemove: (city: string) => void;
  currentCity: string | undefined;
  sortMode?: MonitoredSortMode;
  onSortChange?: (mode: MonitoredSortMode) => void;
  variants?: Variants;
}

type StatusColor = "safe" | "caution" | "unsafe" | "unknown";

function getStatusColor(verdict: string | undefined): StatusColor {
  const v = (verdict || "").toUpperCase();
  if (v === "SAFE") return "safe";
  if (v === "CAUTION") return "caution";
  if (v === "UNSAFE") return "unsafe";
  return "unknown";
}

function getDotColor(status: StatusColor): string {
  if (status === "safe") return "bg-safe";
  if (status === "caution") return "bg-warning";
  if (status === "unsafe") return "bg-danger";
  return "bg-text-muted";
}

export function MonitoredCityGrid({
  entries,
  onSearch,
  onAdd,
  onRemove,
  currentCity,
  sortMode,
  onSortChange,
  variants,
}: MonitoredCityGridProps) {
  const alreadyTracked =
    !!currentCity && entries.some((entry) => entry.city.toLowerCase() === currentCity.toLowerCase());

  return (
    <motion.section variants={variants} className="rounded-card border border-border-default bg-bg-card p-5 shadow-card">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-text-secondary">
          <Radar size={15} className="text-accent-primary" aria-hidden="true" />
          Saved cities
        </h3>
        <div className="flex items-center gap-2">
          {onSortChange && entries.length > 1 && (
            <DropdownMenu
              align="end"
              trigger={
                <button
                  type="button"
                  className="rounded-lg border border-border-default bg-bg-secondary p-1.5 text-text-secondary transition-colors hover:border-border-light hover:text-text-primary"
                  aria-label="Sort monitored cities"
                  title="Sort saved cities"
                >
                  <SlidersHorizontal size={14} aria-hidden="true" />
                </button>
              }
              label="Sort by"
              items={[
                { label: "Highest risk", checked: sortMode === "risk", onClick: () => onSortChange("risk") },
                { label: "AQI", checked: sortMode === "aqi", onClick: () => onSortChange("aqi") },
                { label: "Name", checked: sortMode === "name", onClick: () => onSortChange("name") },
              ]}
            />
          )}
          <button
            type="button"
            disabled={!currentCity || alreadyTracked}
            onClick={() => currentCity && onAdd(currentCity)}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-border-default bg-bg-secondary px-3 py-1.5 text-xs font-medium text-accent-primary transition-colors hover:border-accent-primary/50 disabled:cursor-default disabled:opacity-50"
            aria-label={`Add ${currentCity ?? "current city"} to monitored territories`}
          >
            <Plus size={13} aria-hidden="true" />
            {alreadyTracked ? `Tracking ${currentCity}` : `Track ${currentCity ?? "city"}`}
          </button>
        </div>
      </div>

      {entries.length === 0 ? (
        <p className="text-sm text-text-secondary">
          Save cities here to compare their air quality and temperature at a glance.
        </p>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2.5" role="list" aria-label="Monitored cities">
            {entries.map((entry) => {
              const status = getStatusColor(entry.verdict);
              return (
                <div
                  key={entry.city}
                  role="listitem"
                  className="inline-flex items-center overflow-hidden rounded-full border border-border-default bg-bg-secondary/70 transition-colors hover:border-border-light"
                >
                  <button
                    type="button"
                    onClick={() => onSearch(entry.city)}
                    aria-label={`View safety report for ${entry.city}, status ${entry.verdict}, AQI ${
                      entry.aqi ?? "unavailable"
                    }, temperature ${entry.temp != null ? Math.round(entry.temp) + " degrees Celsius" : "unavailable"}`}
                    className="flex cursor-pointer items-center gap-2.5 py-2 pl-3.5 pr-2.5 text-left transition-colors hover:bg-bg-card-hover"
                  >
                    <span className={`h-2 w-2 shrink-0 rounded-full ${getDotColor(status)}`} aria-hidden="true" />
                    <span className="text-sm font-medium text-text-primary">{entry.city}</span>
                    <span className="font-mono text-xs text-text-secondary">{entry.aqi ?? "—"} AQI</span>
                    <span className="font-mono text-xs text-text-muted">
                      {entry.temp != null ? `${Math.round(entry.temp)}°C` : "—"}
                    </span>
                  </button>
                  <button
                    type="button"
                    aria-label={`Remove ${entry.city} from monitored territories`}
                    onClick={() => onRemove(entry.city)}
                    className="flex h-full cursor-pointer items-center border-l border-border-default px-2.5 py-2 text-text-muted transition-colors hover:bg-danger/10 hover:text-danger"
                    title={`Remove ${entry.city}`}
                  >
                    <X size={13} aria-hidden="true" />
                  </button>
                </div>
              );
            })}
          </div>

          {entries.filter((e) => e.aqi != null).length >= 2 && (
            <div className="space-y-2 border-t border-border-default pt-3" aria-label="Saved cities AQI comparison">
              {entries.map((entry) => {
                if (entry.aqi == null) return null;
                const pct = Math.min(100, Math.max(4, Math.round((entry.aqi / 500) * 100)));
                const bar = entry.aqi <= 100 ? "bg-safe" : entry.aqi <= 200 ? "bg-warning" : "bg-danger";
                return (
                  <div key={`bar-${entry.city}`} className="grid grid-cols-[minmax(5.5rem,7rem)_1fr_3.2rem] items-center gap-3 text-xs tabular-nums">
                    <span className="truncate font-medium text-text-secondary">{entry.city}</span>
                    <div className="h-2 overflow-hidden rounded-full bg-bg-secondary" aria-hidden="true">
                      <div className={`h-full rounded-full ${bar}`} style={{ width: `${pct}%` }} />
                    </div>
                    <span className="text-right font-mono font-semibold text-text-primary">{entry.aqi}</span>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </motion.section>
  );
}
