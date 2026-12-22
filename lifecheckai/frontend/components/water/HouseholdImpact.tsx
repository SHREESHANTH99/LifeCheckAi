"use client";

import { useId, useRef, useState, type KeyboardEvent } from "react";
import type { DomesticAssessment, DomesticParameter, DomesticWater } from "@/lib/api/domesticWater";
import { parameterLabels, showReading } from "./domesticWaterDisplay";

type Use = keyof DomesticWater["current_conditions"];
const tabs: { key: Use; label: string; parameters: DomesticParameter[] }[] = [
  { key: "drinking", label: "Drinking (BIS IS 10500)", parameters: ["ph", "tds", "arsenic", "uranium_raw_ug_l"] },
  { key: "bathing", label: "Bathing (Hair & Skin)", parameters: ["hardness", "ph", "iron"] },
  { key: "laundry", label: "Laundry (Clothes)", parameters: ["iron", "hardness", "tds"] },
  { key: "appliances", label: "Appliances & Pipes", parameters: ["hardness", "chloride", "ph"] },
];

const neutral = "border-border-default bg-bg-secondary text-text-secondary";
const safe = "border-safe/35 bg-safe/10 text-safe";
const warning = "border-warning/35 bg-warning/10 text-warning";
const danger = "border-danger/35 bg-danger/10 text-danger";
const statuses: Record<DomesticAssessment["status"], [string, string]> = {
  meets_tested_limits: ["Meets tested limits", safe],
  permissible_only: ["Permissible limits only", warning],
  exceeds_limits: ["Exceeds limits", danger],
  insufficient_data: ["Insufficient data", neutral],
  low: ["Low impact", safe],
  moderate: ["Moderate impact", warning],
  high: ["High impact", danger],
};

function Assessment({
  report,
  assessment,
  parameters,
  outlook,
}: {
  report: DomesticWater;
  assessment: DomesticAssessment;
  parameters: DomesticParameter[];
  outlook: boolean;
}) {
  const [label, style] = statuses[assessment.status];
  const displayed = [...new Set([...parameters, ...assessment.breached_params, ...assessment.borderline_params])];

  return (
    <section className="min-w-0 space-y-3.5 rounded-card border border-border-default bg-bg-card p-4 shadow-card sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold text-text-primary">{outlook ? "1-year outlook" : "Historical sample assessment"}</h3>
        <span className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${style}`}>{label}</span>
      </div>
      {assessment.hardness_band && (
        <p className="inline-block rounded-md bg-bg-secondary px-2.5 py-1 text-xs font-medium text-text-primary">
          {assessment.hardness_band}
        </p>
      )}
      <dl className="grid gap-2.5 text-sm tabular-nums sm:grid-cols-2">
        {displayed.map((parameter) => {
          const measured = report.readings[parameter];
          const forecast = outlook ? report.forecasts[parameter] : undefined;
          const result = forecast?.value == null ? measured : forecast;
          return (
            <div key={parameter} className="rounded-lg border border-border-default bg-bg-secondary/45 px-3 py-2">
              <dt className="text-xs text-text-muted">{parameterLabels[parameter]}</dt>
              <dd className="mt-0.5 font-mono font-medium text-text-primary">
                {showReading(result?.value, result?.unit ?? "")}
              </dd>
            </div>
          );
        })}
      </dl>
      {assessment.breached_params.length > 0 && (
        <p className="text-xs font-medium text-danger sm:text-sm">
          Limit exceeded · {assessment.breached_params.map((item) => parameterLabels[item]).join(", ")}
        </p>
      )}
      {assessment.borderline_params.length > 0 && (
        <p className="text-xs font-medium text-warning sm:text-sm">
          Above acceptable limit · {assessment.borderline_params.map((item) => parameterLabels[item]).join(", ")}
        </p>
      )}
      {assessment.effects.length > 0 ? (
        <ul className="list-disc space-y-1 pl-4 text-sm leading-relaxed text-text-secondary">
          {assessment.effects.map((effect) => (
            <li key={effect}>{effect}</li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-text-secondary">
          {assessment.status === "insufficient_data"
            ? "Available readings are insufficient for this use."
            : assessment.status === "low"
            ? "Available readings suggest limited impact."
            : "No additional impact details were reported."}
        </p>
      )}
    </section>
  );
}

export function HouseholdImpact({ report }: { report: DomesticWater }) {
  const [selected, setSelected] = useState(0);
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const id = useId();
  const active = tabs[selected];
  const untested = report.current_conditions.drinking.untested_critical_params;

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
        ? tabs.length - 1
        : event.key === "ArrowRight"
        ? (index + 1) % tabs.length
        : event.key === "ArrowLeft"
        ? (index + tabs.length - 1) % tabs.length
        : null;
    if (next == null) return;
    event.preventDefault();
    setSelected(next);
    buttons.current[next]?.focus();
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="space-y-3.5">
      <h2 id={`${id}-heading`} className="text-lg font-semibold text-text-primary">
        Household impact
      </h2>
      <div role="tablist" aria-labelledby={`${id}-heading`} className="grid grid-cols-2 gap-2 md:grid-cols-4">
        {tabs.map((tab, index) => (
          <button
            key={tab.key}
            ref={(node) => {
              buttons.current[index] = node;
            }}
            id={`${id}-tab-${index}`}
            aria-controls={`${id}-panel-${index}`}
            role="tab"
            type="button"
            aria-selected={index === selected}
            tabIndex={index === selected ? 0 : -1}
            onClick={() => setSelected(index)}
            onKeyDown={(event) => onKeyDown(event, index)}
            className={`min-h-11 cursor-pointer rounded-xl border px-3 py-2 text-left text-xs font-semibold transition-colors sm:text-center sm:text-sm ${
              index === selected
                ? "border-accent-primary/65 bg-accent-primary/12 text-accent-primary"
                : "border-border-default bg-bg-card text-text-secondary hover:border-border-light hover:text-text-primary"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>
      {tabs.map((tab, index) => (
        <div
          key={tab.key}
          role="tabpanel"
          hidden={selected !== index}
          id={`${id}-panel-${index}`}
          aria-labelledby={`${id}-tab-${index}`}
          tabIndex={0}
        >
          {selected === index && (
            <>
              <div className="grid gap-4 md:grid-cols-2">
                <Assessment
                  report={report}
                  assessment={report.current_conditions[active.key]}
                  parameters={active.parameters}
                  outlook={false}
                />
                <Assessment
                  report={report}
                  assessment={report.future_outlook[active.key]}
                  parameters={active.parameters}
                  outlook
                />
              </div>
              <p className="mt-2.5 text-xs text-text-muted">
                The outlook carries current estimates forward where forecasts are unavailable.
              </p>
            </>
          )}
        </div>
      ))}
      {untested.length > 0 && (
        <aside
          className="rounded-card border border-warning/35 bg-warning/10 p-4 text-sm"
          aria-labelledby={`${id}-untested`}
        >
          <h3 id={`${id}-untested`} className="font-semibold text-warning">
            Not Tested in This CGWB Sample
          </h3>
          <ul className="mt-2 list-disc space-y-1 pl-4 text-text-secondary">
            {untested.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </aside>
      )}
    </section>
  );
}
