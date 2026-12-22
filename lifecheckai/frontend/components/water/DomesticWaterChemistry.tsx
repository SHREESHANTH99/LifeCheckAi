import type { DomesticParameter, DomesticWater } from "@/lib/api/domesticWater";
import { formatFeatureLabel, parameterLabels, readingNumber, showReading } from "./domesticWaterDisplay";
import {
  MineralTrendForecastChart,
  WaterRangeChart,
  type MineralTrendSeries,
  type WaterRangeItem,
} from "@/components/ui/TrendCharts";

const limits: Record<DomesticParameter, string> = {
  ph: "6.5–8.5",
  tds: "≤500 / ≤2,000 mg/L",
  hardness: "≤200 / ≤600 mg/L as CaCO3",
  chloride: "≤250 / ≤1,000 mg/L",
  sulphate: "≤200 / ≤400 mg/L if magnesium ≤30 mg/L",
  alkalinity: "≤200 / ≤600 mg/L as CaCO3",
  iron: "≤1 mg/L",
  arsenic: "≤0.01 mg/L",
  uranium_raw_ug_l: "≤30 µg/L",
  magnesium: "≤30 / ≤100 mg/L",
  nitrate: "≤45 mg/L",
  fluoride: "≤1 / ≤1.5 mg/L",
  e_coli: "Absent in 100 mL",
  total_coliform: "Absent in 100 mL",
};

const methodNames = {
  lightgbm_1yr: "ML 1-Yr",
  persistence_fallback: "Measured Baseline",
  insufficient_local_history: "Local History Required",
  unavailable: "Unavailable",
};

const basisNames = {
  local_idw: "Distance-weighted estimate",
  nearest_station: "Nearest station",
  unavailable: "Unavailable",
};

const uncertaintyNames = {
  mondrian_conformal: "Mondrian Conformal",
  split_cqr: "Split-CQR",
  empirical_residual: "Empirical",
};

const rangeSpecs: Array<{
  key: DomesticParameter;
  acceptableMax: number;
  permissibleMax: number;
  acceptableMin?: number;
}> = [
  { key: "tds", acceptableMax: 500, permissibleMax: 2000 },
  { key: "hardness", acceptableMax: 200, permissibleMax: 600 },
  { key: "chloride", acceptableMax: 250, permissibleMax: 1000 },
  { key: "sulphate", acceptableMax: 200, permissibleMax: 400 },
  { key: "iron", acceptableMax: 1, permissibleMax: 1 },
  { key: "ph", acceptableMin: 6.5, acceptableMax: 8.5, permissibleMax: 8.5 },
];

const mineralTrendSpecs: Array<{
  key: "tds" | "hardness" | "chloride" | "sulphate" | "alkalinity" | "iron" | "ph";
  label: string;
  unit: string;
  acceptableMax: number;
  permissibleMax: number;
  acceptableMin?: number;
}> = [
  { key: "tds", label: "TDS", unit: "mg/L", acceptableMax: 500, permissibleMax: 2000 },
  { key: "hardness", label: "Hardness", unit: "mg/L as CaCO3", acceptableMax: 200, permissibleMax: 600 },
  { key: "chloride", label: "Chloride", unit: "mg/L", acceptableMax: 250, permissibleMax: 1000 },
  { key: "sulphate", label: "Sulphate", unit: "mg/L", acceptableMax: 200, permissibleMax: 400 },
  { key: "alkalinity", label: "Alkalinity", unit: "mg/L as CaCO3", acceptableMax: 200, permissibleMax: 600 },
  { key: "iron", label: "Iron", unit: "mg/L", acceptableMax: 1, permissibleMax: 1 },
  { key: "ph", label: "pH", unit: "pH", acceptableMin: 6.5, acceptableMax: 8.5, permissibleMax: 8.5 },
];

export function DomesticWaterVisualSummary({ report }: { report: DomesticWater }) {
  const rangeItems: WaterRangeItem[] = rangeSpecs.map((spec) => {
    const measured = report.readings[spec.key];
    const forecast = report.forecasts[spec.key];
    const hasBand = forecast?.forecast_method === "lightgbm_1yr" && forecast.p10 != null && forecast.p90 != null;
    return {
      key: spec.key,
      label: parameterLabels[spec.key],
      unit: measured?.unit ?? forecast?.unit ?? "",
      measured: measured?.value ?? null,
      forecast: forecast?.value ?? null,
      p10: hasBand ? forecast!.p10! : null,
      p90: hasBand ? forecast!.p90! : null,
      acceptableMax: spec.acceptableMax,
      permissibleMax: spec.permissibleMax,
      acceptableMin: spec.acceptableMin,
      uncertaintyLabel: hasBand && forecast?.uncertainty_method ? uncertaintyNames[forecast.uncertainty_method] : null,
    };
  });

  const history = report.mineral_history;
  const trendSeries: MineralTrendSeries[] = history
    ? mineralTrendSpecs.map((spec) => {
        const forecast = report.forecasts[spec.key];
        const hasBand = forecast?.forecast_method === "lightgbm_1yr" && forecast.p10 != null && forecast.p90 != null;
        return {
          ...spec,
          points: history.points.map((pt) => ({
            year: pt.year,
            value: pt[spec.key],
            sampleCount: pt.sample_count,
          })),
          forecast: forecast?.value != null
            ? {
                year: forecast.forecast_year,
                value: forecast.value,
                p10: hasBand ? forecast.p10! : null,
                p90: hasBand ? forecast.p90! : null,
                uncertaintyLabel: hasBand && forecast.uncertainty_method ? uncertaintyNames[forecast.uncertainty_method] : null,
              }
            : undefined,
        };
      })
    : [];

  return (
    <div className="space-y-6">
      {history && trendSeries.length > 0 && (
        <MineralTrendForecastChart
          scopeLabel={history.scope_label}
          matchLevel={history.match_level}
          series={trendSeries}
        />
      )}
      <WaterRangeChart items={rangeItems} />
    </div>
  );
}

export function DomesticWaterChemistry({ report }: { report: DomesticWater }) {
  const rows = (Object.keys(parameterLabels) as DomesticParameter[]).filter(parameter =>
    report.readings[parameter] !== undefined || report.forecasts[parameter] !== undefined,
  );
  const driverGroups = (["hardness", "tds"] as const).map(parameter => ({
    parameter, drivers: report.forecasts[parameter]?.shap_drivers ?? [],
  }));
  const hasDrivers = driverGroups.some(group => group.drivers.length > 0);
  return (
    <section aria-labelledby="borewell-chemistry" className="min-w-0 space-y-4">
      <h2 id="borewell-chemistry" className="text-xl font-semibold">Chemistry and forecasts</h2>
      <p className="max-w-prose text-sm leading-relaxed text-text-secondary">
        Measured values summarize historical regional readings. The BIS column gives acceptable limits first.
        Permissible limits apply when an alternative source is unavailable.{" "}
        <a className="text-accent-primary underline underline-offset-4"
          href="https://www.pib.gov.in/PressReleasePage.aspx?PRID=1807834&lang=2&reg=48">Drinking-water standards</a>
      </p>
      <div
        role="region"
        aria-label="Scrollable chemistry and forecasts table"
        tabIndex={0}
        className="max-w-full overflow-x-auto rounded-card border border-border-default bg-bg-card shadow-card"
      >
        <table className="w-full min-w-[650px] text-left text-sm tabular-nums [&_td]:align-top [&_th]:align-top">
          <thead className="border-b border-border-default bg-bg-secondary/80 text-xs uppercase tracking-wider text-text-muted">
            <tr className="[&_th]:px-4 [&_th]:py-3 [&_th]:font-medium">
              <th scope="col">Parameter</th><th scope="col">Measured</th><th scope="col">BIS IS 10500 Limit</th>
              <th scope="col">1-Yr Forecast (p10–p90)</th><th scope="col">Method / Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-default">
            {rows.map(parameter => {
              const measured = report.readings[parameter];
              const forecast = report.forecasts[parameter];
              const hasRange = forecast?.forecast_method === "lightgbm_1yr" && forecast.p10 != null && forecast.p90 != null;
              return (
                <tr key={parameter} className="transition-colors hover:bg-bg-card-hover/50 [&_td]:px-4 [&_td]:py-3 [&_th]:px-4 [&_th]:py-3">
                  <th scope="row" className="font-medium">{parameterLabels[parameter]}</th>
                  <td>
                    {showReading(measured?.value, measured?.unit ?? "")}
                    {measured?.value != null && (
                      <span className="mt-0.5 block text-xs text-text-secondary">
                        {basisNames[measured.basis]} · {measured.stations_used} {measured.stations_used === 1 ? "station" : "stations"}
                      </span>
                    )}
                    {measured?.unit_note && <span className="mt-0.5 block text-xs text-text-secondary">{measured.unit_note}</span>}
                  </td>
                  <td>{limits[parameter]}</td>
                  <td>
                    {showReading(forecast?.value, forecast?.unit ?? "")}
                    {hasRange && (
                      <span className="mt-0.5 block whitespace-nowrap text-xs text-text-secondary">
                        [{readingNumber(forecast.p10!)}–{readingNumber(forecast.p90!)}] · {forecast.forecast_year}
                        {forecast.uncertainty_method ? ` · ${uncertaintyNames[forecast.uncertainty_method]}` : ""}
                      </span>
                    )}
                  </td>
                  <td>
                    <span className={forecast?.forecast_method === "insufficient_local_history" ? "text-warning" : ""}>
                      {forecast ? methodNames[forecast.forecast_method] : measured?.value == null ? "Untested" : "Measured only"}
                    </span>
                    {forecast && <span className="mt-0.5 block text-xs leading-snug text-text-secondary">{forecast.forecast_note}</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {hasDrivers && (
        <details className="rounded-card border border-border-default bg-bg-card p-5 shadow-card">
          <summary className="cursor-pointer text-sm font-semibold text-text-primary">Model transparency and SHAP drivers</summary>
          <p className="mt-2 text-sm text-text-secondary">SHAP values explain changes to the model estimate on a logarithmic scale.</p>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            {driverGroups.map(({ parameter, drivers }) => (
              <div key={parameter} className="min-w-0">
                <h3 className="font-medium">{parameterLabels[parameter]}</h3>
                {drivers.length === 0 ? <p className="text-sm text-text-secondary">No drivers reported.</p> : (
                  <ul className="mt-1 space-y-1 text-sm text-text-secondary">
                    {drivers.map(driver => (
                      <li key={driver.feature} className="break-words">
                        {formatFeatureLabel(driver.feature)} ·{" "}
                        {driver.direction === "increases_estimate" ? "Raises estimate" : "Lowers estimate"}{" "}
                        <span className="tabular-nums">({driver.impact > 0 ? "+" : ""}{driver.impact.toFixed(3)})</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
    </section>
  );
}
