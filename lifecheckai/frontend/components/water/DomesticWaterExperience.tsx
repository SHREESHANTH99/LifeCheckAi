"use client";

import { useEffect, useRef, useState } from "react";
import { Droplets, ShieldAlert, Wrench } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { getDomesticWater, type DomesticWater, type DomesticWaterQuery } from "@/lib/api/domesticWater";
import { searchIndianLocations } from "@/lib/api/safety";
import { SearchBar } from "@/components/ui/SearchBar";
import { DomesticWaterChemistry, DomesticWaterVisualSummary } from "./DomesticWaterChemistry";
import { DomesticWaterProvenance, SurfaceRiverCard } from "./DomesticWaterSources";
import { formatFeatureLabel, readingNumber } from "./domesticWaterDisplay";
import { HouseholdImpact } from "./HouseholdImpact";

const hotspotLabels: Record<string, string> = {
  nitrate: "Nitrate",
  fluoride: "Fluoride",
  arsenic_ug_l: "Arsenic",
  uranium_ug_l: "Uranium",
  iron: "Iron",
  manganese: "Manganese",
  lead: "Lead",
  ec: "Electrical conductivity",
};

const riskBandStyles = {
  elevated: "border-danger/35 bg-danger/10 text-danger",
  moderate: "border-warning/35 bg-warning/10 text-warning",
  low: "border-safe/35 bg-safe/10 text-safe",
};

const cities = ["Delhi", "Bengaluru", "Jaipur", "Chennai", "Hyderabad", "Jabalpur"];
type Search = { label: string; query: DomesticWaterQuery };
type Result = { search: Search } & (
  | { kind: "ready"; report: DomesticWater }
  | { kind: "error"; coverage: boolean }
);

export function DomesticWaterExperience({ initialCity }: { initialCity: string }) {
  const [search, setSearch] = useState<Search>({ label: initialCity, query: { city: initialCity } });
  const [result, setResult] = useState<Result | null>(null);
  const [locating, setLocating] = useState(false);
  const [locationError, setLocationError] = useState("");
  const locationRequest = useRef(0);
  const latest = useRef<AbortController | null>(null);
  const visible = result?.search === search ? result : null;

  useEffect(() => {
    const controller = new AbortController();
    latest.current = controller;
    const isCurrent = () => latest.current === controller && !controller.signal.aborted;
    void getDomesticWater(search.query, controller.signal).then(
      (report) => {
        if (isCurrent()) setResult({ search, kind: "ready", report });
      },
      (error) => {
        if (!isCurrent()) return;
        const coverage = error instanceof ApiError && (error.status === 404 || error.status === 422);
        setResult({ search, kind: "error", coverage });
      },
    );
    return () => controller.abort();
  }, [search]);

  useEffect(() => () => { locationRequest.current += 1; }, []);

  function runSearch(next: Search) {
    locationRequest.current += 1;
    setLocating(false);
    setLocationError("");
    latest.current?.abort();
    setSearch(next);
  }

  function choose(nextCity: string) {
    const trimmed = nextCity.trim();
    if (trimmed) runSearch({ label: trimmed, query: { city: trimmed } });
  }

  function locateMe() {
    const failure = "Location unavailable. Search for a place, PIN code or coordinates.";
    if (!navigator.geolocation) {
      setLocationError(failure);
      return;
    }
    const request = ++locationRequest.current;
    setLocating(true);
    setLocationError("");
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        if (request !== locationRequest.current) return;
        runSearch({ label: "your location", query: { lat: coords.latitude, lon: coords.longitude } });
      },
      () => {
        if (request !== locationRequest.current) return;
        setLocating(false);
        setLocationError(failure);
      },
      { timeout: 10_000, maximumAge: 60_000 },
    );
  }

  return (
    <div className="min-w-0 space-y-6">
      <header className="space-y-2">
        <p className="inline-flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-accent-primary">
          <Droplets size={14} aria-hidden="true" />
          CGWB Groundwater &amp; BIS IS 10500
        </p>
        <h1 className="text-3xl font-semibold tracking-tight text-text-primary sm:text-4xl">
          Pan-India Borewell &amp; Domestic Impact
        </h1>
        <p className="max-w-2xl text-sm leading-relaxed text-text-secondary sm:text-base">
          Review regional borewell chemistry, what it implies for drinking, bathing, laundry, and appliances, and which
          critical parameters still require a local lab test.
        </p>
      </header>

      <section aria-label="Find borewell conditions" className="space-y-3">
        <SearchBar
          onSearch={choose}
          onUseCurrentLocation={locateMe}
          isLocating={locating}
          locationLabel="Use my location"
          placeholder="City, PIN code, or coordinates"
          fetchSuggestions={searchIndianLocations}
          quickCities={cities}
        />
        {locationError && <p role="status" className="text-sm text-warning">{locationError}</p>}
        <div className="flex flex-wrap items-center gap-2" aria-label="Quick city searches">
          <span className="mr-1 text-xs font-medium text-text-muted">Sample locations:</span>
          {cities.map((quick) => {
            const active = search.label.toLowerCase() === quick.toLowerCase();
            return (
              <button
                key={quick}
                type="button"
                onClick={() => choose(quick)}
                className={`min-h-8 cursor-pointer rounded-full border px-3.5 text-xs font-medium transition-colors ${
                  active
                    ? "border-accent-primary/60 bg-accent-primary/12 text-accent-primary"
                    : "border-border-default bg-bg-card text-text-secondary hover:border-border-light hover:text-text-primary"
                }`}
              >
                {quick}
              </button>
            );
          })}
        </div>
      </section>

      {!visible && (
        <div role="status" className="space-y-4 rounded-card border border-border-default bg-bg-card p-6">
          <p className="text-sm text-text-secondary">Loading borewell coverage for {search.label}…</p>
          <div className="grid gap-3 sm:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="h-14 animate-pulse rounded-lg bg-bg-secondary" />
            ))}
          </div>
        </div>
      )}

      {visible?.kind === "error" && (
        <div role="alert" className="space-y-3 rounded-card border border-warning/35 bg-bg-card p-5 text-sm">
          <p className="flex items-center gap-2 font-medium text-warning">
            <ShieldAlert size={16} aria-hidden="true" />
            {visible.coverage
              ? "No matching location in India. Check the name, PIN code or coordinates."
              : "Borewell data is temporarily unavailable. Try again."}
          </p>
          {!visible.coverage && (
            <button
              type="button"
              onClick={() => runSearch({ ...search })}
              className="rounded-lg border border-border-default bg-bg-secondary px-3.5 py-2 text-xs font-medium text-accent-primary transition-colors hover:border-accent-primary/50"
            >
              Retry
            </button>
          )}
        </div>
      )}

      {visible?.kind === "ready" && (
        <div className="min-w-0 space-y-6">
          {visible.report.coverage_advisory && (
            <aside
              aria-label="Regional groundwater coverage"
              className="rounded-card border border-warning/35 bg-warning/10 p-4 text-sm leading-relaxed text-text-primary"
            >
              {visible.report.coverage_advisory}
            </aside>
          )}

          <DomesticWaterProvenance report={visible.report} />
          <DomesticWaterVisualSummary report={visible.report} />
          <HouseholdImpact report={visible.report} />

          {Object.keys(visible.report.exceedance_probabilities ?? {}).length > 0 && (
            <section
              aria-labelledby="exceedance-risk"
              className="space-y-4 rounded-card border border-border-default bg-bg-card p-5 shadow-card sm:p-6"
            >
              <div>
                <h2 id="exceedance-risk" className="text-lg font-semibold text-text-primary">
                  BIS exceedance risk probabilities
                </h2>
                <p className="mt-1 text-sm leading-relaxed text-text-secondary">
                  Calibrated model estimates from regional borewell monitoring. Confirm household drinking water with a
                  local laboratory test.
                </p>
              </div>
              <ul className="grid gap-4 sm:grid-cols-2">
                {Object.values(visible.report.exceedance_probabilities ?? {}).map((risk) => {
                  const percent = Math.round(risk.probability * 100);
                  const tone = percent >= 65 ? "text-danger" : percent >= 35 ? "text-warning" : "text-safe";
                  return (
                    <li key={risk.label} className="space-y-2 rounded-xl border border-border-default bg-bg-secondary/50 p-3.5">
                      <div className="flex flex-wrap items-baseline justify-between gap-x-2 text-sm">
                        <span className="font-medium text-text-primary">{risk.label}</span>
                        <span className={`font-mono text-sm font-semibold tabular-nums ${tone}`}>{percent}%</span>
                      </div>
                      <meter
                        aria-label={risk.label}
                        min={0}
                        max={1}
                        value={risk.probability}
                        className="block h-2 w-full overflow-hidden rounded-full appearance-none [&::-moz-meter-bar]:bg-accent-primary [&::-webkit-meter-bar]:rounded-full [&::-webkit-meter-bar]:border-0 [&::-webkit-meter-bar]:bg-bg-primary [&::-webkit-meter-optimum-value]:rounded-full [&::-webkit-meter-optimum-value]:bg-accent-primary"
                      />
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {Object.keys(visible.report.regional_screening_risks ?? {}).length > 0 && (
            <section
              aria-labelledby="geogenic-screening-risk"
              className="space-y-4 rounded-card border border-border-default bg-bg-card p-5 shadow-card sm:p-6"
            >
              <div>
                <h2 id="geogenic-screening-risk" className="text-lg font-semibold text-text-primary">
                  Regional geogenic screening risk
                </h2>
                <p className="mt-1 text-sm leading-relaxed text-text-secondary">
                  Hydrogeological risk prior calibrated against CGWB 2025 hotspots using soil, climate, coastline,
                  aquifer, and extraction covariates. Regional screening only—not a household tap test.
                </p>
              </div>
              <ul className="grid gap-4 sm:grid-cols-2">
                {Object.values(visible.report.regional_screening_risks ?? {}).map((risk) => {
                  const percent = Math.round(risk.screening_probability * 100);
                  return (
                    <li key={risk.parameter} className="space-y-2 rounded-xl border border-border-default bg-bg-secondary/50 p-3.5">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                        <span className="font-medium text-text-primary">{risk.label}</span>
                        <div className="flex items-center gap-2">
                          <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold capitalize ${riskBandStyles[risk.risk_band]}`}>
                            {risk.risk_band}
                          </span>
                          <span className="font-mono text-sm font-semibold tabular-nums text-text-primary">{percent}%</span>
                        </div>
                      </div>
                      <meter
                        aria-label={risk.label}
                        min={0}
                        max={1}
                        value={risk.screening_probability}
                        className="block h-2 w-full overflow-hidden rounded-full appearance-none [&::-moz-meter-bar]:bg-accent-primary [&::-webkit-meter-bar]:rounded-full [&::-webkit-meter-bar]:border-0 [&::-webkit-meter-bar]:bg-bg-primary [&::-webkit-meter-optimum-value]:rounded-full [&::-webkit-meter-optimum-value]:bg-accent-primary"
                      />
                      <p className="text-xs leading-relaxed text-text-secondary">
                        District-CV ROC-AUC {risk.district_cv_roc_auc.toFixed(2)}
                        {risk.top_drivers.length > 0
                          ? ` · Key drivers: ${risk.top_drivers.slice(0, 3).map(formatFeatureLabel).join(", ")}`
                          : ""}
                      </p>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {(visible.report.cgwb_2025_hotspots?.length ?? 0) > 0 && (
            <section
              aria-labelledby="cgwb-hotspots"
              className="space-y-3 rounded-card border border-border-default bg-bg-card p-5 shadow-card sm:p-6"
            >
              <div>
                <h2 id="cgwb-hotspots" className="text-lg font-semibold text-text-primary">
                  Verified CGWB 2025 exceedances within 25 km
                </h2>
                <p className="mt-1 text-sm text-text-secondary">
                  Pre-Monsoon 2024 borewell samples exceeding BIS IS 10500 limits reported in CGWB 2025 Annexures.
                </p>
              </div>
              <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {(visible.report.cgwb_2025_hotspots ?? []).map((spot) => (
                  <li key={spot.parameter} className="rounded-xl border border-border-default bg-bg-secondary/50 p-3.5 text-sm tabular-nums">
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="font-semibold text-text-primary">{hotspotLabels[spot.parameter] ?? spot.parameter}</span>
                      <span className="font-mono text-xs text-warning">
                        {spot.wells_within_25km} {spot.wells_within_25km === 1 ? "well" : "wells"}
                      </span>
                    </div>
                    <p className="mt-1 font-mono text-xs text-text-primary">
                      Max {readingNumber(spot.max_value_within_25km)} {spot.unit} · BIS limit {readingNumber(spot.bis_threshold)} {spot.unit}
                    </p>
                    <p className="mt-1 text-xs text-text-secondary">
                      Nearest: {spot.nearest_location} ({readingNumber(spot.nearest_distance_km)} km)
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section aria-labelledby="home-treatment" className="space-y-3">
            <h2 id="home-treatment" className="flex items-center gap-2 text-lg font-semibold text-text-primary">
              <Wrench size={17} className="text-accent-primary" aria-hidden="true" />
              Recommended home treatment
            </h2>
            <ul className="grid gap-3 sm:grid-cols-2">
              {[...visible.report.recommended_treatment]
                .sort((a, b) => a.priority - b.priority)
                .map((item) => (
                  <li
                    key={item.treatment}
                    className="min-w-0 rounded-card border border-border-default bg-bg-card p-4 shadow-card"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <h3 className="font-semibold text-text-primary">{item.treatment}</h3>
                      <span className="shrink-0 rounded-full border border-border-default bg-bg-secondary px-2 py-0.5 font-mono text-[11px] text-text-secondary">
                        P{item.priority}
                      </span>
                    </div>
                    <p className="mt-1.5 break-words text-sm leading-relaxed text-text-secondary">{item.reason}</p>
                    {item.note && <p className="mt-1.5 text-xs leading-relaxed text-text-muted">{item.note}</p>}
                  </li>
                ))}
            </ul>
          </section>

          <DomesticWaterChemistry report={visible.report} />
          {visible.report.jjm_rural_supply_context && (
            <aside
              aria-labelledby="jjm-rural-context"
              className="space-y-3 rounded-card border border-border-default bg-bg-card p-5 shadow-card"
            >
              <div>
                <h2 id="jjm-rural-context" className="text-base font-semibold text-text-primary">
                  Rural public supply context · {visible.report.jjm_rural_supply_context.state} ({visible.report.jjm_rural_supply_context.financial_year})
                </h2>
                <p className="mt-1 text-xs text-text-secondary">
                  {visible.report.jjm_rural_supply_context.scope_note}
                </p>
              </div>
              <dl className="grid gap-3 text-sm tabular-nums sm:grid-cols-3">
                <div className="rounded-lg border border-border-default bg-bg-secondary/45 p-3">
                  <dt className="text-xs text-text-muted">Official lab samples</dt>
                  <dd className="mt-1 font-mono font-medium text-text-primary">
                    {visible.report.jjm_rural_supply_context.lab_samples_tested.toLocaleString("en-IN")}
                  </dd>
                </div>
                <div className="rounded-lg border border-border-default bg-bg-secondary/45 p-3">
                  <dt className="text-xs text-text-muted">Lab contamination rate</dt>
                  <dd className="mt-1 font-mono font-medium text-text-primary">
                    {visible.report.jjm_rural_supply_context.contamination_rate_pct != null
                      ? `${readingNumber(visible.report.jjm_rural_supply_context.contamination_rate_pct)}%`
                      : "Unavailable"}
                  </dd>
                </div>
                <div className="rounded-lg border border-border-default bg-bg-secondary/45 p-3">
                  <dt className="text-xs text-text-muted">Remedial action coverage</dt>
                  <dd className="mt-1 font-mono font-medium text-text-primary">
                    {visible.report.jjm_rural_supply_context.remedial_coverage_pct != null
                      ? `${readingNumber(visible.report.jjm_rural_supply_context.remedial_coverage_pct)}%`
                      : "Unavailable"}
                  </dd>
                </div>
              </dl>
              {(visible.report.jjm_rural_supply_context.up_ecoli_contamination_rate_pct != null ||
                visible.report.jjm_rural_supply_context.up_total_coliform_contamination_rate_pct != null) && (
                <p className="text-xs text-text-secondary tabular-nums">
                  UP WQMIS microbial lab rates:{" "}
                  {visible.report.jjm_rural_supply_context.up_ecoli_contamination_rate_pct != null
                    ? `E. coli ${readingNumber(visible.report.jjm_rural_supply_context.up_ecoli_contamination_rate_pct)}%`
                    : ""}
                  {visible.report.jjm_rural_supply_context.up_ecoli_contamination_rate_pct != null &&
                  visible.report.jjm_rural_supply_context.up_total_coliform_contamination_rate_pct != null
                    ? " · "
                    : ""}
                  {visible.report.jjm_rural_supply_context.up_total_coliform_contamination_rate_pct != null
                    ? `Total coliform ${readingNumber(visible.report.jjm_rural_supply_context.up_total_coliform_contamination_rate_pct)}%`
                    : ""}
                </p>
              )}
            </aside>
          )}
          {visible.report.nearby_surface_river && <SurfaceRiverCard river={visible.report.nearby_surface_river} />}
        </div>
      )}
    </div>
  );
}
