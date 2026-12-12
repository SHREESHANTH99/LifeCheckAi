import type { DomesticWater } from "@/lib/api/domesticWater";
import { displayDate, readingNumber } from "./domesticWaterDisplay";

const confidenceStyles = {
  high: "border-accent-primary/35 text-accent-primary",
  medium: "border-warning/35 text-warning",
  low: "border-warning/35 text-warning",
};
const distance = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 });

export function DomesticWaterProvenance({ report, cityCentre }: { report: DomesticWater; cityCentre?: string }) {
  const { station, hydrogeology: hydro } = report;
  const slope = hydro.gwl_depletion_slope_m_per_yr;
  const aquifers = [...new Set([hydro.aquifer_pas_name, hydro.aquifer_mas_name].filter(Boolean))];
  return (
    <section aria-labelledby="borewell-location" className="space-y-4 rounded-xl border border-border-default bg-bg-card p-4 sm:p-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="borewell-location" className="break-words text-xl font-semibold">
            {report.city ?? cityCentre ?? `${station.district}, ${station.state}`}
          </h2>
          <p className="mt-1 break-words text-sm text-text-secondary">
            Nearest CGWB borewell · {station.station_name} · {distance.format(station.distance_km)} km away
          </p>
          {cityCentre && report.city == null && (
            <p className="mt-1 text-xs text-text-secondary">City-centre query · Station in {station.district}, {station.state}</p>
          )}
        </div>
        <span className={`rounded-full border px-3 py-1 text-xs font-medium ${confidenceStyles[report.spatial_confidence]}`}>
          <span className="capitalize">{report.spatial_confidence}</span> spatial confidence
        </span>
      </header>
      <dl className="grid gap-3 border-t border-border-default pt-4 text-sm tabular-nums sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-text-secondary">Latest station sample</dt>
          <dd className="mt-1"><time dateTime={station.sample_date}>{displayDate(station.sample_date)}</time></dd>
        </div>
        <div>
          <dt className="text-text-secondary">Aquifer</dt>
          <dd className="mt-1 break-words">{aquifers.join(" · ") || "Unavailable"}</dd>
        </div>
        <div>
          <dt className="text-text-secondary">Water-table depth</dt>
          <dd className="mt-1">{hydro.latest_gwl_m == null ? "Unavailable" : `${readingNumber(hydro.latest_gwl_m)} m`}</dd>
        </div>
        <div>
          <dt className="text-text-secondary">Water-table trend</dt>
          <dd className="mt-1">{slope == null ? "Unavailable" : slope === 0 ? "Stable · 0 m/yr" :
            `${slope > 0 ? "Dropping" : "Rising"} · ${readingNumber(Math.abs(slope))} m/yr`}</dd>
        </div>
      </dl>
      {hydro.rainfall_departure_pct != null && (
        <div className="rounded-lg border border-border-default px-3 py-2 text-sm tabular-nums">
          <p className="font-medium">Seasonal Recharge Context</p>
          <p className="mt-1 text-text-secondary">
            IMD rainfall departure {hydro.rainfall_departure_pct > 0 ? "+" : ""}{readingNumber(hydro.rainfall_departure_pct)}%
            {hydro.rainfall_as_of ? <> as of <time dateTime={hydro.rainfall_as_of}>{displayDate(hydro.rainfall_as_of)}</time></> : " · Date unavailable"}
          </p>
        </div>
      )}
      <p className="border-l-2 border-accent-primary/50 pl-3 text-sm leading-relaxed text-text-secondary">
        Regional CGWB borewell monitoring. Household tap water may blend municipal supply. Use a household lab test to check for microbes.
        Individual readings can come from different dates.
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
    <aside aria-labelledby="river-context" className="space-y-3 rounded-xl border border-border-default bg-bg-secondary p-4 sm:p-5">
      <h2 id="river-context" className="font-semibold">Surface River · {river.dataset} {river.sample_year} · River monitoring only</h2>
      <p className="break-words text-sm text-text-secondary">{river.station_name} · {distance.format(river.distance_km)} km away</p>
      <dl className="grid gap-3 text-sm tabular-nums sm:grid-cols-3">
        {readings.map(([label, value]) => (
          <div key={label}><dt className="text-text-secondary">{label}</dt><dd className="mt-1">{value}</dd></div>
        ))}
      </dl>
    </aside>
  );
}
