"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { getDomesticWater, type DomesticWater } from "@/lib/api/domesticWater";
import { DomesticWaterChemistry } from "./DomesticWaterChemistry";
import { DomesticWaterProvenance, SurfaceRiverCard } from "./DomesticWaterSources";
import { HouseholdImpact } from "./HouseholdImpact";

const cities = ["Delhi", "Bengaluru", "Jaipur", "Chennai", "Hyderabad", "Jabalpur"];
const cityCentres = new Map([
  ["jaipur", { label: "Jaipur", lat: 26.9124, lon: 75.7873 }],
  ["jabalpur", { label: "Jabalpur", lat: 23.1815, lon: 79.9864 }],
]);
type Search = { city: string };
type Result = { search: Search } & (
  | { kind: "ready"; report: DomesticWater }
  | { kind: "error"; coverage: boolean }
);

export function DomesticWaterExperience({ initialCity }: { initialCity: string }) {
  const [city, setCity] = useState(initialCity);
  const [search, setSearch] = useState<Search>({ city: initialCity });
  const [result, setResult] = useState<Result | null>(null);
  const latest = useRef<AbortController | null>(null);
  const visible = result?.search === search ? result : null;
  const centre = cityCentres.get(search.city.toLowerCase());

  useEffect(() => {
    const controller = new AbortController();
    latest.current = controller;
    const isCurrent = () => latest.current === controller && !controller.signal.aborted;
    const query = centre ? { lat: centre.lat, lon: centre.lon } : search;
    void getDomesticWater(query, controller.signal).then(
      report => { if (isCurrent()) setResult({ search, kind: "ready", report }); },
      error => {
        if (!isCurrent()) return;
        const coverage = error instanceof ApiError && (error.status === 404 || error.status === 422);
        setResult({ search, kind: "error", coverage });
      },
    );
    return () => controller.abort();
  }, [search, centre]);

  function choose(nextCity: string) {
    const trimmed = nextCity.trim();
    if (!trimmed) return;
    latest.current?.abort();
    setCity(trimmed);
    setSearch({ city: trimmed });
  }

  return (
    <div className="min-w-0 space-y-6">
      <header className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Pan-India Borewell &amp; Domestic Impact</h1>
        <p className="max-w-prose text-text-secondary">Check regional groundwater readings and what they may mean for household use.</p>
      </header>
      <section aria-label="Find borewell conditions" className="space-y-3">
        <form className="flex items-end gap-2" onSubmit={event => { event.preventDefault(); choose(city); }}>
          <label className="min-w-0 flex-1 text-sm font-medium">
            Indian city
            <input value={city} onChange={event => setCity(event.target.value)} maxLength={120} required
              className="mt-1 block min-h-11 w-full rounded-lg border border-border-default bg-bg-card px-3 text-base" />
          </label>
          <button type="submit" className="min-h-11 rounded-lg border border-accent-primary/50 bg-accent-primary/10 px-4 text-sm font-semibold text-accent-primary">Search</button>
        </form>
        <div className="flex flex-wrap gap-2" aria-label="Quick city searches">
          {cities.map(quick => (
            <button key={quick} type="button" onClick={() => choose(quick)}
              className="min-h-9 rounded-full border border-border-default bg-bg-card px-3 text-sm text-text-secondary hover:border-accent-primary/50 hover:text-accent-primary">
              {quick}
            </button>
          ))}
        </div>
      </section>

      {!visible && <p role="status" className="rounded-lg border border-border-default p-4 text-sm text-text-secondary">Loading borewell coverage for {search.city}…</p>}
      {visible?.kind === "error" && (
        <div role="alert" className="space-y-3 rounded-lg border border-warning/30 p-4 text-sm">
          <p className="text-warning">
            {visible.coverage
              ? "No CGWB borewell coverage for this location. Try an Indian city or coordinates inside India."
              : "Borewell data is temporarily unavailable. Try again."}
          </p>
          {!visible.coverage && <button type="button" onClick={() => choose(search.city)}
            className="min-h-9 rounded-md border border-border-default px-3 font-medium text-accent-primary">Retry</button>}
        </div>
      )}
      {visible?.kind === "ready" && (
        <div className="min-w-0 space-y-6">
          <DomesticWaterProvenance report={visible.report} cityCentre={centre?.label} />
          <HouseholdImpact report={visible.report} />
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
