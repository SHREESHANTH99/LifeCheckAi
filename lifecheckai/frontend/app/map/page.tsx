"use client";

import { Suspense, useCallback, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Flame, Map as MapIcon, Users } from "lucide-react";
import { useSafetyData } from "@/app/hooks/useSafetyData";
import { SearchBar } from "@/components/ui/SearchBar";
import { CrowdReportModal } from "@/components/realtime/CrowdReportModal";
import { ConditionsMap, type FireDetection } from "@/components/map/ConditionsMap";
import { useRealtime } from "@/hooks/useRealtime";
import { getMapCityAqi, searchIndianLocations } from "@/lib/api/safety";
import { apiClient } from "@/lib/api/client";

const emptyFires: FireDetection[] = [];

function aqiDot(aqi: number | null) {
  if (aqi == null) return "bg-text-muted";
  if (aqi <= 100) return "bg-safe";
  if (aqi <= 200) return "bg-warning";
  return "bg-danger";
}

function MapContent() {
  const router = useRouter();
  const requested = useSearchParams().get("city") ?? undefined;
  const { data, search: selectCity, error, loading } = useSafetyData(requested);
  const coordinates = data?.coordinates;
  const lat = coordinates?.lat;
  const lon = coordinates?.lon;
  const deviceLocation = !requested && ["coordinate_input", "browser_geolocation"].includes(data?.geocoding?.source ?? "");
  const { presence, crowdReports, activeUserCount, addCrowdReport, voteOnReport } = useRealtime({
    city: data?.city,
    lat,
    lon,
    includeActivity: false,
  });
  const [showFires, setShowFires] = useState(false);
  const citiesQuery = useQuery({
    queryKey: ["map-city-aqi"],
    queryFn: ({ signal }) => getMapCityAqi(signal),
    staleTime: 300_000,
    refetchInterval: 300_000,
    retry: 1,
  });
  const cities = new Map((citiesQuery.data?.cities ?? []).map((row) => [row.city, row.air]));
  if (data) {
    const defaultReading = cities.get(data.city);
    if (data.air_quality.aqi != null || !defaultReading) cities.set(data.city, data.air_quality);
  }
  const fires = useQuery({
    queryKey: ["fires", lat, lon],
    queryFn: ({ signal }) =>
      apiClient<{ fires: FireDetection[]; available: boolean }>("/api/hazards/fires", {
        params: { lat, lon, radius_km: 300 },
        signal,
      }),
    enabled: showFires && lat != null && lon != null,
    retry: false,
    staleTime: 60_000,
  });

  const search = useCallback(
    (city: string) => {
      if (!city.trim()) return;
      selectCity(city);
      router.push(`/map?city=${encodeURIComponent(city.trim())}`);
    },
    [selectCity, router],
  );
  const mapCities = useMemo(
    () =>
      (citiesQuery.data?.cities ?? []).flatMap((city) =>
        city.coordinates ? [{ city: city.city, ...city.coordinates, ...city.air }] : [],
      ),
    [citiesQuery.data],
  );
  const cityName = data?.city;
  const selected = useMemo(
    () => (!deviceLocation && cityName && lat != null && lon != null ? { city: cityName, lat, lon } : undefined),
    [deviceLocation, cityName, lat, lon],
  );

  return (
    <div className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-8 sm:py-9">
      <header className="space-y-1.5">
        <p className="inline-flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-accent-primary">
          <MapIcon size={14} aria-hidden="true" />
          OpenStreetMap &amp; NASA FIRMS
        </p>
        <h1 className="text-3xl font-semibold tracking-tight text-text-primary">Conditions map</h1>
        <p className="text-sm text-text-secondary">
          Choose a city to compare air quality, toggle satellite fire detections, or review nearby community reports.
        </p>
      </header>

      <div className="grid gap-5 lg:grid-cols-[minmax(17rem,0.85fr)_minmax(0,2fr)]">
        <aside aria-label="City list" className="min-w-0 space-y-3">
          <SearchBar
            onSearch={search}
            placeholder="City, PIN, or lat, lon"
            fetchSuggestions={searchIndianLocations}
          />
          {citiesQuery.isPending && <p role="status" className="text-xs text-text-secondary">Loading city AQI…</p>}
          {citiesQuery.isError && <p role="status" className="text-xs text-warning">City AQI feed temporarily unavailable.</p>}
          <ul className="divide-y divide-border-default overflow-hidden rounded-card border border-border-default bg-bg-card shadow-card">
            {[...cities].map(([city, current]) => {
              const badge =
                current.aqi == null
                  ? "No current reading"
                  : `AQI ${current.aqi}${current.source === "open_meteo" ? " · CAMS" : ""}`;
              const isSelected = data?.city === city;
              const barPct = current.aqi == null ? 0 : Math.min(100, Math.max(4, Math.round((current.aqi / 500) * 100)));
              return (
                <li key={city}>
                  <button
                    type="button"
                    aria-label={`${city}, ${badge}`}
                    aria-current={isSelected ? "location" : undefined}
                    onClick={() => search(isSelected ? requested ?? city : city)}
                    className={`flex w-full cursor-pointer flex-col gap-1.5 px-4 py-3 text-left text-sm transition-colors ${
                      isSelected ? "bg-accent-primary/10 text-text-primary" : "hover:bg-bg-card-hover"
                    }`}
                  >
                    <span className="flex w-full flex-wrap items-center justify-between gap-x-3">
                      <span className="flex items-center gap-2.5 font-medium">
                        <span className={`h-2 w-2 shrink-0 rounded-full ${aqiDot(current.aqi)}`} aria-hidden="true" />
                        {city}
                      </span>
                      <span title={current.provenance ?? undefined} className="font-mono text-xs tabular-nums text-text-secondary">
                        {badge}
                      </span>
                    </span>
                    {current.aqi != null && (
                      <span className="block h-1 w-full overflow-hidden rounded-full bg-bg-secondary" aria-hidden="true">
                        <span className={`block h-full rounded-full ${aqiDot(current.aqi)}`} style={{ width: `${barPct}%` }} />
                      </span>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        </aside>

        <div className="min-w-0 space-y-4">
          {loading && !data && (
            <p role="status" className="rounded-card border border-border-default bg-bg-card p-4 text-sm text-text-secondary">
              Checking city conditions…
            </p>
          )}
          {error && !data && (
            <p role="status" className="rounded-card border border-warning/35 bg-warning/10 p-4 text-sm text-warning">
              {error}
            </p>
          )}
          {data && (
            <section className="rounded-card border border-border-default bg-bg-card p-5 shadow-card">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <h2 className="break-words text-xl font-semibold text-text-primary">{data.city}</h2>
                  <p className="text-sm text-text-secondary">{data.formatted_address}</p>
                </div>
                <div className="flex flex-wrap gap-2 text-xs font-medium">
                  <Link
                    href={`/dashboard?city=${encodeURIComponent(requested ?? data.city)}`}
                    className="rounded-lg border border-border-default bg-bg-secondary px-3 py-1.5 text-accent-primary transition-colors hover:border-accent-primary/50"
                  >
                    Open dashboard
                  </Link>
                  <Link
                    href={`/water?city=${encodeURIComponent(requested ?? data.city)}`}
                    className="rounded-lg border border-border-default bg-bg-secondary px-3 py-1.5 text-text-primary transition-colors hover:border-border-light"
                  >
                    Check groundwater
                  </Link>
                </div>
              </div>
              <p className="mt-3 font-mono text-sm tabular-nums text-text-primary">
                AQI {data.air_quality.aqi ?? "unavailable"} · {data.air_quality.category} ·{" "}
                {data.weather.temp_celsius == null ? "Temperature unavailable" : `${data.weather.temp_celsius} °C`}
              </p>
              {data.air_quality.provenance && (
                <p className="mt-1.5 text-xs text-text-secondary">{data.air_quality.provenance}</p>
              )}
              {data.air_quality.station_name && (
                <p className="mt-1 text-xs text-text-muted">
                  {data.air_quality.station_name}
                  {data.air_quality.station_distance_km == null ? "" : ` · ${data.air_quality.station_distance_km} km away`}
                </p>
              )}
            </section>
          )}

          <ConditionsMap
            selected={selected}
            cities={mapCities}
            presence={presence}
            reports={crowdReports}
            fires={showFires ? fires.data?.fires ?? emptyFires : emptyFires}
            onSelect={search}
            onVote={voteOnReport}
          />

          <div className="space-y-3 rounded-card border border-border-default bg-bg-card p-4 text-sm shadow-card">
            <div className="flex flex-wrap items-center justify-between gap-3">
              {data && lat != null && lon != null ? (
                <div className="flex flex-wrap items-center gap-4">
                  <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-text-primary">
                    <input
                      type="checkbox"
                      checked={showFires}
                      onChange={(event) => setShowFires(event.target.checked)}
                      className="h-4 w-4 accent-accent-primary"
                    />
                    <Flame size={14} className="text-warning" aria-hidden="true" />
                    NASA FIRMS detections
                  </label>
                  {data.city !== "Selected coordinates" && (
                    <CrowdReportModal
                      key={data.city}
                      city={data.city}
                      lat={Number(lat.toFixed(2))}
                      lon={Number(lon.toFixed(2))}
                      onSubmit={addCrowdReport}
                    />
                  )}
                </div>
              ) : (
                <span className="text-xs text-text-secondary">Select a city to enable satellite fire layers or submit a report.</span>
              )}
              <span className="inline-flex items-center gap-1.5 text-xs text-text-muted">
                <Users size={13} aria-hidden="true" />
                {activeUserCount == null ? "Viewer count unavailable" : `${activeUserCount} viewers`}
              </span>
            </div>

            {showFires && data && (
              <p role="status" className="text-xs text-text-secondary">
                {fires.isPending
                  ? "Loading satellite detections…"
                  : fires.isError || !fires.data?.available
                  ? "Satellite feed unavailable."
                  : `${fires.data.fires.length} satellite detections returned within 300 km.`}
              </p>
            )}

            {crowdReports.length > 0 && (
              <ul className="divide-y divide-border-default border-t border-border-default pt-2">
                {crowdReports.slice(0, 5).map((row) => (
                  <li className="py-2.5" key={row.id}>
                    <span className="text-xs font-semibold text-text-primary">
                      Unverified community report · {row.city}
                    </span>
                    <p className="mt-0.5 break-words text-xs text-text-secondary">
                      {row.description || row.type.replaceAll("_", " ")}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export default function MapPage() {
  return (
    <Suspense fallback={<p className="p-6 text-sm text-text-secondary" role="status">Loading map…</p>}>
      <MapContent />
    </Suspense>
  );
}
