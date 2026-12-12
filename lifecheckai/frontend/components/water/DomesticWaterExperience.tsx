"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { getDomesticWater, type DomesticWater, type DomesticWaterQuery } from "@/lib/api/domesticWater";
import { searchIndianLocations } from "@/lib/api/safety";
import { SearchBar } from "@/components/ui/SearchBar";
import { DomesticWaterChemistry } from "./DomesticWaterChemistry";
import { DomesticWaterProvenance, SurfaceRiverCard } from "./DomesticWaterSources";
import { HouseholdImpact } from "./HouseholdImpact";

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
      report => { if (isCurrent()) setResult({ search, kind: "ready", report }); },
      error => {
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
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      if (request !== locationRequest.current) return;
      runSearch({ label: "your location", query: { lat: coords.latitude, lon: coords.longitude } });
    }, () => {
      if (request !== locationRequest.current) return;
      setLocating(false);
      setLocationError(failure);
    }, { timeout: 10_000, maximumAge: 60_000 });
  }

  return (
    <div className="min-w-0 space-y-6">
      <header className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Pan-India Borewell &amp; Domestic Impact</h1>
        <p className="max-w-prose text-text-secondary">Check regional groundwater readings and what they may mean for household use.</p>
      </header>
      <section aria-label="Find borewell conditions" className="space-y-3">
        <SearchBar onSearch={choose} onUseCurrentLocation={locateMe} isLocating={locating}
          locationLabel="Use my location" placeholder="Search a place, PIN code or coordinates"
          fetchSuggestions={searchIndianLocations} quickCities={cities} />
        {locationError && <p role="status" className="text-sm text-text-secondary">{locationError}</p>}
        <div className="flex flex-wrap gap-2" aria-label="Quick city searches">
          {cities.map(quick => (
            <button key={quick} type="button" onClick={() => choose(quick)}
              className="min-h-9 rounded-full border border-border-default bg-bg-card px-3 text-sm text-text-secondary hover:border-accent-primary/50 hover:text-accent-primary">
              {quick}
            </button>
          ))}
        </div>
      </section>

      {!visible && <p role="status" className="rounded-lg border border-border-default p-4 text-sm text-text-secondary">Loading borewell coverage for {search.label}…</p>}
      {visible?.kind === "error" && (
        <div role="alert" className="space-y-3 rounded-lg border border-warning/30 p-4 text-sm">
          <p className="text-warning">
            {visible.coverage
              ? "No matching location in India. Check the name, PIN code or coordinates."
              : "Borewell data is temporarily unavailable. Try again."}
          </p>
          {!visible.coverage && <button type="button" onClick={() => runSearch({ ...search })}
            className="min-h-9 rounded-md border border-border-default px-3 font-medium text-accent-primary">Retry</button>}
        </div>
      )}
      {visible?.kind === "ready" && (
        <div className="min-w-0 space-y-6">
          {visible.report.coverage_advisory && (
            <aside aria-label="Regional groundwater coverage" className="rounded-xl border border-border-default bg-bg-card p-4 text-sm leading-relaxed text-text-secondary">
              {visible.report.coverage_advisory}
            </aside>
          )}
          <DomesticWaterProvenance report={visible.report} />
          <HouseholdImpact report={visible.report} />
          {Object.keys(visible.report.exceedance_probabilities ?? {}).length > 0 && (
            <section aria-labelledby="exceedance-risk" className="space-y-3 rounded-xl border border-border-default bg-bg-card p-4">
              <h2 id="exceedance-risk" className="text-xl font-semibold">BIS exceedance risk probabilities</h2>
              <p className="text-sm leading-relaxed text-text-secondary">
                Model estimates from regional borewell monitoring. Confirm your household water with a local test.
              </p>
              <ul className="grid gap-3 sm:grid-cols-2">
                {Object.values(visible.report.exceedance_probabilities ?? {}).map(risk => {
                  const percent = Math.round(risk.probability * 100);
                  return (
                    <li key={risk.label} className="space-y-1.5">
                      <div className="flex flex-wrap justify-between gap-x-2 text-sm">
                        <span>{risk.label}</span>
                        <span className="tabular-nums">{percent}%</span>
                      </div>
                      <meter aria-label={risk.label} min={0} max={1} value={risk.probability}
                        className="block h-2 w-full appearance-none [&::-webkit-meter-bar]:border-0 [&::-webkit-meter-bar]:bg-bg-primary [&::-webkit-meter-optimum-value]:bg-accent-primary [&::-moz-meter-bar]:bg-accent-primary" />
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
          <section aria-labelledby="home-treatment" className="space-y-3">
            <h2 id="home-treatment" className="text-xl font-semibold">Recommended home treatment</h2>
            <ul className="grid gap-2 sm:grid-cols-2">
              {[...visible.report.recommended_treatment].sort((a, b) => a.priority - b.priority).map(item => (
                <li key={item.treatment} className="min-w-0 rounded-lg border border-border-default bg-bg-card p-3">
                  <h3 className="font-medium">{item.treatment}</h3>
                  <p className="mt-1 break-words text-sm leading-relaxed text-text-secondary">{item.reason}</p>
                  {item.note && <p className="mt-1 text-xs leading-relaxed text-text-secondary">{item.note}</p>}
                </li>
              ))}
            </ul>
          </section>
          <DomesticWaterChemistry report={visible.report} />
          {visible.report.nearby_surface_river && <SurfaceRiverCard river={visible.report.nearby_surface_river} />}
        </div>
      )}
    </div>
  );
}
