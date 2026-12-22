"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { useSafety } from "@/app/context/SafetyContext";
import { WaterRiskSummary } from "@/components/water/WaterMetrics";
import {
  useWaterModelMetricsQuery, useWaterPredictionQuery, useWaterStatesQuery,
  useWaterStationsQuery, useWaterTrendsQuery,
} from "@/hooks/queries/useWaterQuery";
import { waterKeys } from "@/hooks/queries/queryKeys";
import { getWaterNearby } from "@/lib/api/water";
import type { WaterTrends } from "@/types/water";
import { HistoricalTrendChart } from "@/components/ui/TrendCharts";

const table = "w-full table-fixed text-left text-sm tabular-nums [&_th]:py-2 [&_td]:py-2";
const input = "mt-1 w-full min-w-0 rounded-lg border border-border-default bg-bg-card p-2 text-text-primary";

const trendSeriesMeta: Array<{ key: string; label: string; unit: string; limitMax?: number; limitMin?: number }> = [
  { key: "tds", label: "TDS", unit: "mg/L", limitMax: 500 },
  { key: "ph", label: "pH", unit: "", limitMin: 6.5, limitMax: 8.5 },
  { key: "conductivity", label: "Conductivity", unit: "µS/cm", limitMax: 1500 },
  { key: "nitrate", label: "Nitrate", unit: "mg/L", limitMax: 45 },
  { key: "fluoride", label: "Fluoride", unit: "mg/L", limitMax: 1.5 },
  { key: "bod", label: "BOD", unit: "mg/L", limitMax: 3 },
];

function reading(value: number | null | undefined) {
  return value == null ? "—" : value.toLocaleString("en-IN", { maximumSignificantDigits: 5 });
}

function MonitoringHistory({ trends }: { trends: WaterTrends }) {
  const available = trendSeriesMeta.filter((meta) =>
    (trends.parameters[meta.key] ?? []).some((v) => v != null && Number.isFinite(v)),
  );
  const [selectedParam, setSelectedParam] = useState<string>(available[0]?.key ?? "tds");
  const activeMeta = available.find((m) => m.key === selectedParam) ?? available[0];
  const first = trends.years[0];
  const last = trends.years.at(-1);
  if (first == null || last == null) return <p>No annual readings were returned.</p>;
  const byYear = new Map(trends.years.map((year, index) => [year, index]));
  return (
    <div className="space-y-4">
      {activeMeta && (
        <div className="space-y-3 rounded-xl border border-border-default bg-bg-secondary/35 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-medium text-text-secondary">
              Multi-year trend ({first}–{last}) · gaps show missing or quarantined years
            </p>
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Historical trend parameter">
              {available.map((meta) => (
                <button
                  key={meta.key}
                  type="button"
                  aria-pressed={activeMeta.key === meta.key}
                  onClick={() => setSelectedParam(meta.key)}
                  className={`cursor-pointer rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors ${
                    activeMeta.key === meta.key
                      ? "border-accent-primary/60 bg-accent-primary/15 text-accent-primary"
                      : "border-border-default bg-bg-card text-text-secondary hover:text-text-primary"
                  }`}
                >
                  {meta.label}
                </button>
              ))}
            </div>
          </div>
          <HistoricalTrendChart
            years={trends.years}
            values={trends.parameters[activeMeta.key] ?? []}
            sampleCounts={trends.sample_counts}
            label={activeMeta.label}
            unit={activeMeta.unit}
            limitMax={activeMeta.limitMax}
            limitMin={activeMeta.limitMin}
          />
        </div>
      )}
      <table className={table}>
        <caption className="text-left text-sm text-text-secondary">Annual mean readings · — indicates missing data</caption>
        <thead><tr><th scope="col">Year</th><th scope="col">pH</th><th scope="col">TDS · mg/L</th><th scope="col">Samples</th></tr></thead>
        <tbody className="divide-y divide-border-default">
          {Array.from({ length: last - first + 1 }, (_, offset) => first + offset).map(year => {
            const index = byYear.get(year);
            return <tr key={year}><th scope="row">{year}</th>
              <td>{index == null ? "—" : reading(trends.parameters.ph?.[index])}</td>
              <td>{index == null ? "—" : reading(trends.parameters.tds?.[index])}</td>
              <td>{trends.sample_counts[String(year)] ?? "—"}</td>
            </tr>;
          })}
        </tbody>
      </table>
    </div>
  );
}

export function WaterStationExplorer({ requestedState }: { requestedState: string }) {
  const { state } = useSafety();
  const queryClient = useQueryClient();
  const [selection, setSelection] = useState<{ region: string; station: string } | null>(null);
  const region = selection?.region ?? (requestedState || state.safetyData?.water?.state || "");
  const station = selection?.station ?? "";
  const [locating, setLocating] = useState(false);
  const [nearbyMessage, setNearbyMessage] = useState("");
  const request = useRef(0);
  const states = useWaterStatesQuery();
  const stations = useWaterStationsQuery(region);
  const args = { state: region, stationId: station || undefined };
  const prediction = useWaterPredictionQuery(args);
  const trends = useWaterTrendsQuery(args);
  const metrics = useWaterModelMetricsQuery();
  const result = prediction.data;

  function choose(nextRegion: string, nextStation = "") {
    request.current += 1;
    setNearbyMessage("");
    setLocating(false);
    setSelection({ region: nextRegion, station: nextStation });
  }

  function locate() {
    const id = ++request.current;
    if (!navigator.geolocation) {
      setNearbyMessage("Device location unavailable. Choose a state above.");
      return;
    }
    setLocating(true);
    setNearbyMessage("");
    navigator.geolocation.getCurrentPosition(async ({ coords }) => {
      if (id !== request.current) return;
      try {
        const nearby = await getWaterNearby(coords.latitude, coords.longitude);
        if (id !== request.current) return;
        const selected = nearby.prediction;
        const match = selected.matched_station?.id;
        queryClient.setQueryData(waterKeys.prediction(selected.state, match), selected);
        queryClient.setQueryData(waterKeys.trends(selected.state, match), nearby.trends);
        setSelection({ region: selected.state, station: match ?? "" });
        setNearbyMessage(selected.resolved_place?.coordinate_source && selected.resolved_place.coordinate_source !== "cpcb_station"
          ? "Matched by area. A verified station distance is unavailable." : "");
      } catch {
        if (id === request.current) setNearbyMessage("No nearby result is available. Choose a state and station above.");
      } finally {
        if (id === request.current) setLocating(false);
      }
    }, () => {
      if (id !== request.current) return;
      setLocating(false);
      setNearbyMessage("Device location was unavailable or denied. Choose a state above.");
    }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 });
  }

  return (
    <div className="space-y-6 pt-5">
      <header className="space-y-2">
        <h2 className="text-xl font-semibold tracking-tight">CPCB groundwater monitoring</h2>
        <p className="max-w-prose text-text-secondary">CPCB historical samples from monitoring stations. Household drinking water requires its own test.</p>
        {state.safetyData && <Link className="text-sm text-accent-primary underline" href={`/dashboard?city=${encodeURIComponent(state.safetyData.city)}`}>Outdoor conditions in {state.safetyData.city}</Link>}
      </header>
      <section className="space-y-3 border-y border-border-default py-4" aria-label="Monitoring site">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="min-w-0 text-sm font-medium">State or union territory
            <select className={input} value={region} onChange={event => choose(event.target.value)}>
              <option value="">Choose a state</option>
              {states.data?.states.map(item => <option key={item.name} value={item.name}>{item.name}</option>)}
            </select>
          </label>
          <label className="min-w-0 text-sm font-medium">Monitoring station
            <select className={input} disabled={!region || stations.isPending} value={station} onChange={event => choose(region, event.target.value)}>
              <option value="">State summary</option>
              {stations.data?.stations.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </label>
        </div>
        <button type="button" onClick={locate} disabled={locating} className="text-sm font-medium text-accent-primary underline disabled:opacity-60">
          {locating ? "Finding a nearby station…" : "Find a station near me"}
        </button>
        {(nearbyMessage || states.isError || stations.isError) && <p role="status" className="text-sm text-warning">
          {nearbyMessage || (states.isError ? "State catalog unavailable." : "Station list unavailable. The state summary may still be available.")}
        </p>}
      </section>
      {region && (
        <section aria-label="Latest sample" className="space-y-3">
          <h2 className="break-words text-xl font-semibold">{result?.matched_station?.name ?? trends.data?.matched_station?.name ?? region}</h2>
          <p className="text-sm text-text-secondary">
            CPCB groundwater · {station ? "Monitoring station" : "State summary"} ·{" "}
            {result ? `Sample year ${result.year} · ${result.sample_count} records` : "Latest sample"}
          </p>
          {prediction.isPending && <p role="status">Loading sample assessment…</p>}
          {prediction.isError && <p role="status" className="text-warning">Sample assessment unavailable. Available historical readings are shown below.</p>}
          {result && (
            <>
              <p className="text-sm font-medium">
                BIS IS 10500 sample assessment · {result.bis_status === "unverified" ? "Unverified" :
                  result.bis_status === "not_drinkable" ? "Recorded limit exceedance" : "No exceedance in tested criteria"}
              </p>
              {!!result.untested_critical_params?.length && (
                <p className="rounded-lg border border-warning/30 bg-warning/10 p-3 text-sm text-warning">
                  Untested critical parameters · {result.untested_critical_params.map(name => name.replaceAll("_", " ")).join(", ")}
                </p>
              )}
              <table className={table}>
                <thead><tr><th scope="col">Parameter</th><th scope="col">Reading</th><th scope="col">Assessment</th></tr></thead>
                <tbody className="divide-y divide-border-default">
                  {result.parameter_statuses.map(parameter => {
                    const breach = result.violations.some(item => item.param === parameter.param);
                    return <tr key={parameter.param}>
                      <th scope="row" className="font-normal">{parameter.label}</th>
                      <td>{reading(parameter.value)}{parameter.value != null && parameter.unit ? ` ${parameter.unit}` : ""}</td>
                      <td className={breach ? "text-danger" : "text-text-secondary"}>
                        {breach ? "Limit exceeded" : parameter.value == null ? "Unreported" : "Reported"}
                      </td>
                    </tr>;
                  })}
                </tbody>
              </table>
            </>
          )}
        </section>
      )}
      {region && (
        <section aria-label="Annual monitoring" className="space-y-2 border-t border-border-default py-4">
          <h2 className="text-xl font-semibold">Monitoring history</h2>
          {trends.data ? <MonitoringHistory trends={trends.data} /> : <p role="status" className="text-sm text-text-secondary">
            {trends.isError ? "Historical readings unavailable." : "Loading annual readings…"}
          </p>}
        </section>
      )}
      {result && <details className="rounded-xl border border-border-default p-4">
        <summary className="cursor-pointer font-semibold">Future chemical risk and model evaluation</summary>
        <div className="mt-3 space-y-3">
          <WaterRiskSummary prediction={result} />
          <p className="text-sm text-text-secondary">Estimated exceedance at the next observed station-year.</p>
          {metrics.data && <dl className="grid gap-3 text-sm sm:grid-cols-2">
            <div><dt>Temporal holdout ROC-AUC</dt><dd className="font-semibold tabular-nums">{metrics.data.roc_auc.toFixed(4)}</dd></div>
            <div><dt>Station-disjoint ROC-AUC</dt><dd className="font-semibold tabular-nums">{metrics.data.group_cv_roc_auc?.toFixed(4) ?? "Unavailable"}</dd></div>
          </dl>}
        </div>
      </details>}
    </div>
  );
}
