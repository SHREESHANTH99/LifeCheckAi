import type { DomesticParameter, DomesticWater } from "@/lib/api/domesticWater";
import { parameterLabels, readingNumber, showReading } from "./domesticWaterDisplay";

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

const features: Record<string, string> = {
  lat: "Latitude", lon: "Longitude", aquifer_pas_code: "Principal aquifer",
  aquifer_mas_name: "Major aquifer", state: "State", month: "Month", is_post_monsoon: "Post-monsoon season",
  latest_gwl_m: "Latest water-table depth", gwl_depletion_slope_m_per_yr: "Water-table trend",
  lag1_val: "Most recent earlier annual reading", lag2_val: "Second-most-recent annual reading",
  yoy_delta: "Historical year-over-year change", years_since_lag1: "Years since the previous reading",
  lag1_ec: "Earlier electrical conductivity", lag1_ph: "Earlier pH", idw5_other_stations: "Nearby station readings",
};

export function DomesticWaterChemistry({ report }: { report: DomesticWater }) {
  const rows = (Object.keys(parameterLabels) as DomesticParameter[]).filter(parameter =>
    report.readings[parameter] !== undefined || report.forecasts[parameter] !== undefined,
  );
  const driverGroups = (["hardness", "tds"] as const).map(parameter => ({
    parameter, drivers: report.forecasts[parameter]?.shap_drivers ?? [],
  }));
  const hasDrivers = driverGroups.some(group => group.drivers.length > 0);
  return (
    <section aria-labelledby="borewell-chemistry" className="min-w-0 space-y-3">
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
                        {features[driver.feature] ?? driver.feature.replaceAll("_", " ")} ·{" "}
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
