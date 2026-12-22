import type { DomesticWater } from "@/lib/api/domesticWater";
import { displayDate, readingNumber } from "./domesticWaterDisplay";
import { ExtractionStageGauge } from "@/components/ui/TrendCharts";

const confidenceStyles = {
  high: "border-safe/35 bg-safe/10 text-safe",
  medium: "border-warning/35 bg-warning/10 text-warning",
  low: "border-warning/35 bg-warning/10 text-warning",
};
const extractionStyles: Record<string, string> = {
  Safe: "border-safe/35 bg-safe/10 text-safe",
  "Semi-Critical": "border-warning/35 bg-warning/10 text-warning",
  Critical: "border-danger/35 bg-danger/10 text-danger",
  "Over-Exploited": "border-danger/35 bg-danger/10 text-danger",
  Saline: "border-warning/35 bg-warning/10 text-warning",
  Unknown: "border-border-default bg-bg-secondary text-text-secondary",
};
const distance = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 });

export function DomesticWaterProvenance({ report }: { report: DomesticWater }) {
  const { station, hydrogeology: hydro, ingres_extraction_context: ingres } = report;
  const slope = hydro.gwl_depletion_slope_m_per_yr;
  const aquifers = [...new Set([hydro.aquifer_pas_name, hydro.aquifer_mas_name].filter(Boolean))];

  return (
    <section
      aria-labelledby="borewell-location"
      className="space-y-4 rounded-card border border-border-default bg-bg-card p-5 shadow-card sm:p-6"
    >
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="borewell-location" className="break-words text-2xl font-semibold tracking-tight text-text-primary">
            {report.city === "Selected coordinates" ? report.resolved_place : report.city ?? report.resolved_place}
          </h2>
          <p className="mt-1 break-words text-sm text-text-secondary">
            Nearest CGWB borewell · <span className="text-text-primary">{station.station_name}</span> ·{" "}
            <span className="font-mono text-xs">{distance.format(station.distance_km)} km</span> away
          </p>
        </div>
        <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${confidenceStyles[report.spatial_confidence]}`}>
          <span className="capitalize">{report.spatial_confidence}</span> spatial confidence
        </span>
      </header>

      <dl className="grid gap-3 border-t border-border-default pt-4 text-sm tabular-nums sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-border-default bg-bg-secondary/45 p-3">
          <dt className="text-xs font-medium text-text-muted">Latest station sample</dt>
          <dd className="mt-1 font-medium text-text-primary">
            <time dateTime={station.sample_date}>{displayDate(station.sample_date)}</time>
            {report.sample_age_days != null && (
              <span className="block text-xs font-normal text-text-secondary">
                {report.sample_age_days.toLocaleString("en-IN")} days old
              </span>
            )}
          </dd>
        </div>
        <div className="rounded-xl border border-border-default bg-bg-secondary/45 p-3">
          <dt className="text-xs font-medium text-text-muted">Aquifer</dt>
          <dd className="mt-1 break-words font-medium text-text-primary">{aquifers.join(" · ") || "Unavailable"}</dd>
        </div>
        <div className="rounded-xl border border-border-default bg-bg-secondary/45 p-3">
          <dt className="text-xs font-medium text-text-muted">Water-table depth</dt>
          <dd className="mt-1 font-mono text-base font-semibold text-text-primary">
            {hydro.latest_gwl_m == null ? "Unavailable" : `${readingNumber(hydro.latest_gwl_m)} m`}
          </dd>
        </div>
        <div className="rounded-xl border border-border-default bg-bg-secondary/45 p-3">
          <dt className="text-xs font-medium text-text-muted">Water-table trend</dt>
          <dd className="mt-1 font-medium text-text-primary">
            {slope == null
              ? "Unavailable"
              : slope === 0
              ? "Stable · 0 m/yr"
              : `${slope > 0 ? "Dropping" : "Rising"} · ${readingNumber(Math.abs(slope))} m/yr`}
          </dd>
        </div>
      </dl>

      {(hydro.rainfall_departure_pct != null || ingres) && (
        <div className="grid gap-3 sm:grid-cols-2">
          {hydro.rainfall_departure_pct != null && (
            <div className="rounded-xl border border-border-default bg-bg-secondary/45 px-4 py-3 text-sm tabular-nums">
              <p className="text-xs font-semibold uppercase tracking-wider text-text-secondary">Seasonal Recharge Context</p>
              <p className="mt-1 text-text-primary">
                IMD rainfall departure{" "}
                <span className="font-mono font-semibold">
                  {hydro.rainfall_departure_pct > 0 ? "+" : ""}
                  {readingNumber(hydro.rainfall_departure_pct)}%
                </span>
                {hydro.rainfall_as_of ? (
                  <span className="text-text-secondary">
                    {" "}
                    as of <time dateTime={hydro.rainfall_as_of}>{displayDate(hydro.rainfall_as_of)}</time>
                  </span>
                ) : (
                  " · Date unavailable"
                )}
              </p>
            </div>
          )}

          {ingres && (
            <div className="rounded-xl border border-border-default bg-bg-secondary/45 px-4 py-3 text-sm tabular-nums">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-semibold uppercase tracking-wider text-text-secondary">
                  IN-GRES {ingres.assessment_year} Extraction Stage
                </p>
                <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${extractionStyles[ingres.extraction_category] ?? extractionStyles.Unknown}`}>
                  {ingres.extraction_category}
                </span>
              </div>
              <p className="mt-1 text-text-primary">
                {ingres.stage_of_extraction_pct != null ? (
                  <span className="font-mono font-semibold">{readingNumber(ingres.stage_of_extraction_pct)}%</span>
                ) : (
                  "Stage unavailable"
                )}{" "}
                <span className="text-text-secondary">
                  · {ingres.district}
                  {ingres.match_level === "state_median" ? " (state median)" : ""}
                  {ingres.total_assessment_units
                    ? ` · ${(ingres.over_exploited_units ?? 0) + (ingres.critical_units ?? 0)}/${ingres.total_assessment_units} stressed units`
                    : ""}
                </span>
              </p>
              <ExtractionStageGauge pct={ingres.stage_of_extraction_pct} />
            </div>
          )}
        </div>
      )}

      <p className="border-l-2 border-accent-primary/60 pl-3.5 text-xs leading-relaxed text-text-secondary sm:text-sm">
        Regional CGWB borewell monitoring. Household tap water may blend municipal supply. Use a household lab test to
        check for microbes. Individual readings can come from different dates.
      </p>
    </section>
  );
}

function range(min: number | null, max: number | null, unit: string) {
  if (min != null && max != null) return `${readingNumber(min)}–${readingNumber(max)} ${unit}`;
  if (min != null) return `Reported minimum ${readingNumber(min)} ${unit}`;
  if (max != null) return `Reported maximum ${readingNumber(max)} ${unit}`;
  return "Unavailable";
}

export function SurfaceRiverCard({ river }: { river: NonNullable<DomesticWater["nearby_surface_river"]> }) {
  const readings = [
    ["Dissolved oxygen (DO)", range(river.dissolved_oxygen_min_mg_l, river.dissolved_oxygen_max_mg_l, "mg/L")],
    ["Biochemical oxygen demand (BOD)", range(river.bod_min_mg_l, river.bod_max_mg_l, "mg/L")],
    ["Fecal coliform", range(river.fecal_coliform_min_mpn_per_100_ml, river.fecal_coliform_max_mpn_per_100_ml, "MPN/100 mL")],
  ];
  return (
    <aside
      aria-labelledby="river-context"
      className="space-y-3 rounded-card border border-border-default bg-bg-card p-5 shadow-card"
    >
      <div>
        <h2 id="river-context" className="text-base font-semibold text-text-primary">
          Surface River · {river.dataset} {river.sample_year} · River monitoring only
        </h2>
        <p className="mt-1 break-words text-sm text-text-secondary">
          {river.station_name} · {distance.format(river.distance_km)} km away
        </p>
      </div>
      <dl className="grid gap-3 text-sm tabular-nums sm:grid-cols-3">
        {readings.map(([label, value]) => (
          <div key={label} className="rounded-lg border border-border-default bg-bg-secondary/45 p-3">
            <dt className="text-xs text-text-muted">{label}</dt>
            <dd className="mt-1 font-mono font-medium text-text-primary">{value}</dd>
          </div>
        ))}
      </dl>
    </aside>
  );
}
