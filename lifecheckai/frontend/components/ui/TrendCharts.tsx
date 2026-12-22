"use client";

import { useId, useState } from "react";
import { formatForecastTime } from "@/lib/forecast";
import { readingNumber } from "@/components/water/domesticWaterDisplay";

export interface HourlyPoint {
  time: string;
  aqi: number | null;
  temperature: number | null;
  verdict: "SAFE" | "CAUTION" | "UNSAFE";
}

interface HourlyForecastChartProps {
  hours: HourlyPoint[];
  timezone: string;
  safeWindow?: { start: string; end: string; verdict: string } | null;
  metric: "aqi" | "temperature";
}

function aqiStroke(aqi: number | null): string {
  if (aqi == null) return "rgb(var(--rgb-text-muted))";
  if (aqi <= 100) return "rgb(var(--rgb-safe))";
  if (aqi <= 200) return "rgb(var(--rgb-warning))";
  return "rgb(var(--rgb-danger))";
}

function verdictPill(verdict: "SAFE" | "CAUTION" | "UNSAFE"): string {
  if (verdict === "SAFE") return "border-safe/35 bg-safe/10 text-safe";
  if (verdict === "CAUTION") return "border-warning/35 bg-warning/10 text-warning";
  return "border-danger/35 bg-danger/10 text-danger";
}

function buildSegments(points: Array<{ x: number; y: number } | null>): string[] {
  const segments: string[] = [];
  let current: Array<{ x: number; y: number }> = [];
  const flush = () => {
    if (current.length >= 2) {
      segments.push(current.map((pt, i) => `${i === 0 ? "M" : "L"}${pt.x.toFixed(1)},${pt.y.toFixed(1)}`).join(" "));
    }
    current = [];
  };
  for (const pt of points) {
    if (pt == null) flush();
    else current.push(pt);
  }
  flush();
  return segments;
}

function buildAreaPaths(points: Array<{ x: number; y: number } | null>, baselineY: number): string[] {
  const areas: string[] = [];
  let current: Array<{ x: number; y: number }> = [];
  const flush = () => {
    if (current.length >= 2) {
      const line = current.map((pt, i) => `${i === 0 ? "M" : "L"}${pt.x.toFixed(1)},${pt.y.toFixed(1)}`).join(" ");
      const last = current[current.length - 1];
      const first = current[0];
      areas.push(`${line} L${last.x.toFixed(1)},${baselineY.toFixed(1)} L${first.x.toFixed(1)},${baselineY.toFixed(1)} Z`);
    }
    current = [];
  };
  for (const pt of points) {
    if (pt == null) flush();
    else current.push(pt);
  }
  flush();
  return areas;
}

export function HourlyForecastChart({ hours, timezone, safeWindow, metric }: HourlyForecastChartProps) {
  const gradId = useId();
  const [activeIndex, setActiveIndex] = useState<number | null>(null);

  if (hours.length === 0) return null;

  const width = 680;
  const height = 204;
  const pad = { top: 18, right: 16, bottom: 30, left: 40 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  const values = hours
    .map((h) => (metric === "aqi" ? h.aqi : h.temperature))
    .filter((v): v is number => v != null && Number.isFinite(v));

  if (values.length === 0) {
    return (
      <p className="py-6 text-center text-sm text-text-secondary">
        No numeric {metric === "aqi" ? "AQI" : "temperature"} points available for this window.
      </p>
    );
  }

  let yMin = 0;
  let yMax = 250;
  if (metric === "aqi") {
    const peak = Math.max(...values, 120);
    yMax = peak <= 150 ? 200 : peak <= 250 ? 300 : peak <= 380 ? 400 : Math.ceil(peak / 50) * 50;
  } else {
    const lo = Math.min(...values);
    const hi = Math.max(...values);
    yMin = Math.floor((lo - 2) / 2) * 2;
    yMax = Math.ceil((hi + 2) / 2) * 2;
    if (yMax <= yMin) yMax = yMin + 4;
  }

  const xOf = (index: number) =>
    hours.length === 1 ? pad.left + innerW / 2 : pad.left + (index / (hours.length - 1)) * innerW;
  const yOf = (val: number) => pad.top + innerH - ((val - yMin) / (yMax - yMin)) * innerH;

  const plotted = hours.map((h, i) => {
    const v = metric === "aqi" ? h.aqi : h.temperature;
    return v == null ? null : { x: xOf(i), y: yOf(v), value: v };
  });

  const lineSegments = buildSegments(plotted);
  const areaPaths = buildAreaPaths(plotted, pad.top + innerH);

  let safeBand: { x1: number; x2: number; labelX: number } | null = null;
  if (safeWindow) {
    const startIdx = hours.findIndex((h) => h.time.startsWith(safeWindow.start));
    if (startIdx >= 0) {
      const endIdx = Math.min(hours.length - 1, startIdx + 2);
      const x1 = Math.min(xOf(startIdx), width - pad.right - 14);
      const x2 = Math.min(width - pad.right, Math.max(xOf(endIdx), x1 + 14));
      const labelX = Math.max(pad.left + 26, Math.min(width - pad.right - 26, (x1 + x2) / 2));
      safeBand = { x1, x2, labelX };
    }
  }

  const yTicks = metric === "aqi"
    ? [0, 100, 200, yMax].filter((v, idx, arr) => v <= yMax && arr.indexOf(v) === idx)
    : [yMin, Math.round((yMin + yMax) / 2), yMax];

  const step = hours.length <= 24 ? 6 : 12;
  const xTickIndices = Array.from({ length: hours.length }, (_, i) => i).filter(
    (i) => i === 0 || i === hours.length - 1 || i % step === 0,
  );

  const selectedIdx = activeIndex != null && activeIndex < hours.length ? activeIndex : 0;
  const focused = hours[selectedIdx];
  const strokeColor = metric === "aqi" ? "rgb(var(--rgb-accent-primary))" : "rgb(var(--rgb-warning))";

  const minVal = Math.min(...values);
  const maxVal = Math.max(...values);
  const ariaSummary =
    metric === "aqi"
      ? `${hours.length}-hour AQI forecast ranging from ${Math.round(minVal)} to ${Math.round(maxVal)}.`
      : `${hours.length}-hour temperature forecast ranging from ${minVal.toFixed(1)} to ${maxVal.toFixed(1)} degrees Celsius.`;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border-default bg-bg-secondary/50 px-3.5 py-2.5 text-xs tabular-nums">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="font-mono font-semibold text-text-primary">
            {formatForecastTime(focused.time, timezone, true)}
          </span>
          <span className="text-text-secondary">
            AQI{" "}
            <strong className="font-mono text-text-primary">
              {focused.aqi ?? "—"}
            </strong>
          </span>
          <span className="text-text-secondary">
            Temp{" "}
            <strong className="font-mono text-text-primary">
              {focused.temperature != null ? `${focused.temperature} °C` : "—"}
            </strong>
          </span>
        </div>
        <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${verdictPill(focused.verdict)}`}>
          {focused.verdict === "SAFE" ? "Safe" : focused.verdict === "CAUTION" ? "Caution" : "Unsafe"}
        </span>
      </div>

      <div className="w-full overflow-hidden">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="h-auto w-full select-none"
          role="img"
          aria-label={ariaSummary}
          onMouseLeave={() => setActiveIndex(null)}
        >
          <defs>
            <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={strokeColor} stopOpacity="0.26" />
              <stop offset="100%" stopColor={strokeColor} stopOpacity="0.01" />
            </linearGradient>
          </defs>

          {safeBand && (
            <g>
              <rect
                x={safeBand.x1}
                y={pad.top}
                width={Math.max(12, safeBand.x2 - safeBand.x1)}
                height={innerH}
                fill="rgb(var(--rgb-safe))"
                fillOpacity="0.11"
                rx="4"
              />
              <text
                x={safeBand.labelX}
                y={pad.top + 11}
                textAnchor="middle"
                fontSize="9.5"
                fontWeight="600"
                fill="rgb(var(--rgb-safe))"
              >
                Best 2h
              </text>
            </g>
          )}

          {yTicks.map((tick) => {
            const y = yOf(tick);
            const isThreshold = metric === "aqi" && (tick === 100 || tick === 200);
            return (
              <g key={tick}>
                <line
                  x1={pad.left}
                  x2={width - pad.right}
                  y1={y}
                  y2={y}
                  stroke={
                    isThreshold
                      ? tick === 100
                        ? "rgb(var(--rgb-safe))"
                        : "rgb(var(--rgb-warning))"
                      : "rgb(var(--rgb-border-default))"
                  }
                  strokeOpacity={isThreshold ? "0.45" : "0.9"}
                  strokeDasharray={isThreshold ? "4 4" : undefined}
                  strokeWidth="1"
                />
                <text
                  x={pad.left - 8}
                  y={y + 3.5}
                  textAnchor="end"
                  fontSize="10"
                  fill="rgb(var(--rgb-text-muted))"
                >
                  {metric === "aqi" ? tick : `${tick}°`}
                </text>
              </g>
            );
          })}

          {areaPaths.map((d, idx) => (
            <path key={`a-${idx}`} d={d} fill={`url(#${gradId})`} />
          ))}

          {lineSegments.map((d, idx) => (
            <path
              key={`l-${idx}`}
              d={d}
              fill="none"
              stroke={strokeColor}
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          ))}

          {plotted[selectedIdx] && (
            <g>
              <line
                x1={plotted[selectedIdx]!.x}
                x2={plotted[selectedIdx]!.x}
                y1={pad.top}
                y2={pad.top + innerH}
                stroke="rgb(var(--rgb-border-light))"
                strokeDasharray="2 3"
                strokeWidth="1"
              />
              <circle
                cx={plotted[selectedIdx]!.x}
                cy={plotted[selectedIdx]!.y}
                r="4.5"
                fill={metric === "aqi" ? aqiStroke(focused.aqi) : strokeColor}
                stroke="rgb(var(--rgb-bg-card))"
                strokeWidth="2"
              />
            </g>
          )}

          {xTickIndices.map((idx) => (
            <text
              key={`x-${idx}`}
              x={xOf(idx)}
              y={height - 8}
              textAnchor={idx === 0 ? "start" : idx === hours.length - 1 ? "end" : "middle"}
              fontSize="10"
              fill="rgb(var(--rgb-text-muted))"
            >
              {formatForecastTime(hours[idx].time, timezone, false)}
            </text>
          ))}

          {hours.map((h, i) => {
            const x = xOf(i);
            const sliceW = hours.length > 1 ? innerW / (hours.length - 1) : innerW;
            return (
              <rect
                key={h.time}
                x={Math.max(pad.left, x - sliceW / 2)}
                y={pad.top}
                width={sliceW}
                height={innerH}
                fill="transparent"
                className="cursor-crosshair"
                onMouseEnter={() => setActiveIndex(i)}
                onClick={() => setActiveIndex(i)}
              />
            );
          })}
        </svg>
      </div>
    </div>
  );
}

export interface WaterRangeItem {
  key: string;
  label: string;
  unit: string;
  measured: number | null;
  forecast: number | null;
  p10: number | null;
  p90: number | null;
  acceptableMax: number;
  permissibleMax: number;
  acceptableMin?: number;
  uncertaintyLabel?: string | null;
}

export function WaterRangeChart({ items }: { items: WaterRangeItem[] }) {
  const visible = items.filter((item) => item.measured != null || item.forecast != null);
  if (visible.length === 0) return null;

  return (
    <div
      className="space-y-4 rounded-card border border-border-default bg-bg-card p-5 shadow-card"
      role="region"
      aria-label="Measured chemistry versus 1-year forecast and BIS limits"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-text-primary">BIS limit comparison &amp; 1-year range</h3>
          <p className="mt-0.5 text-xs text-text-secondary">
            Solid dot shows regional measured value; hollow marker and bar show the 1-year ML forecast (p10–p90).
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[11px] text-text-secondary">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-text-primary" aria-hidden="true" />
            Measured
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full border-2 border-accent-primary bg-bg-card" aria-hidden="true" />
            1-Yr Forecast
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-4 rounded-sm bg-safe/25" aria-hidden="true" />
            BIS Acceptable
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-4 rounded-sm bg-warning/25" aria-hidden="true" />
            Permissible
          </span>
        </div>
      </div>

      <ul className="space-y-3.5">
        {visible.map((item) => {
          const isPh = item.acceptableMin != null;
          const domainMin = isPh ? 5 : 0;
          const numericCandidates = [item.measured, item.forecast, item.p90].filter((v): v is number => v != null);
          const peak = Math.max(...numericCandidates, item.permissibleMax);
          const domainMax = isPh ? 10 : Math.max(item.permissibleMax * 1.2, peak * 1.12);
          const pct = (val: number) =>
            Math.max(0, Math.min(100, ((val - domainMin) / (domainMax - domainMin)) * 100));

          const accStart = isPh ? pct(item.acceptableMin!) : 0;
          const accEnd = pct(item.acceptableMax);
          const permEnd = pct(item.permissibleMax);

          const hasBand = item.p10 != null && item.p90 != null;
          const bandLeft = hasBand ? pct(Math.min(item.p10!, item.p90!)) : 0;
          const bandRight = hasBand ? pct(Math.max(item.p10!, item.p90!)) : 0;

          const latestVal = item.measured ?? item.forecast!;
          const statusTone = isPh
            ? latestVal >= item.acceptableMin! && latestVal <= item.acceptableMax
              ? "text-safe"
              : "text-danger"
            : latestVal <= item.acceptableMax
            ? "text-safe"
            : latestVal <= item.permissibleMax
            ? "text-warning"
            : "text-danger";

          return (
            <li key={item.key} className="space-y-1.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2 text-xs tabular-nums">
                <div className="flex items-center gap-2">
                  <span className="font-medium text-text-primary">{item.label}</span>
                  {item.uncertaintyLabel && (
                    <span className="rounded-full border border-border-default bg-bg-secondary px-2 py-0.5 text-[10px] text-text-muted">
                      {item.uncertaintyLabel}
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-3 font-mono">
                  {item.measured != null && (
                    <span className={`font-semibold ${statusTone}`}>
                      {readingNumber(item.measured)} {item.unit === "pH" ? "pH" : item.unit}
                    </span>
                  )}
                  {item.forecast != null && (
                    <span className="text-text-secondary">
                      1-yr: {readingNumber(item.forecast)}
                      {hasBand ? ` [${readingNumber(item.p10!)}–${readingNumber(item.p90!)}]` : ""}
                    </span>
                  )}
                </div>
              </div>

              <div className="relative h-5 w-full overflow-hidden rounded-full border border-border-default bg-danger/15">
                <div
                  className="absolute inset-y-0 bg-safe/30"
                  style={{ left: `${accStart}%`, width: `${Math.max(0, accEnd - accStart)}%` }}
                />
                {!isPh && permEnd > accEnd && (
                  <div
                    className="absolute inset-y-0 bg-warning/25"
                    style={{ left: `${accEnd}%`, width: `${Math.max(0, permEnd - accEnd)}%` }}
                  />
                )}

                {isPh ? (
                  <>
                    <div className="absolute inset-y-0 w-px bg-safe/70" style={{ left: `${accStart}%` }} />
                    <div className="absolute inset-y-0 w-px bg-safe/70" style={{ left: `${accEnd}%` }} />
                  </>
                ) : (
                  <>
                    <div className="absolute inset-y-0 w-px bg-safe/70" style={{ left: `${accEnd}%` }} />
                    {item.permissibleMax > item.acceptableMax && (
                      <div className="absolute inset-y-0 w-px bg-warning/75" style={{ left: `${permEnd}%` }} />
                    )}
                  </>
                )}

                {hasBand && (
                  <div
                    className="absolute top-1/2 h-2 -translate-y-1/2 rounded-full bg-accent-primary/70"
                    style={{ left: `${bandLeft}%`, width: `${Math.max(2, bandRight - bandLeft)}%` }}
                  />
                )}

                {item.forecast != null && (
                  <span
                    className="absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-accent-primary bg-bg-card"
                    style={{ left: `${pct(item.forecast)}%` }}
                    title={`1-year forecast: ${readingNumber(item.forecast)}`}
                  />
                )}

                {item.measured != null && (
                  <span
                    className="absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-text-primary ring-2 ring-bg-card"
                    style={{ left: `${pct(item.measured)}%` }}
                    title={`Measured: ${readingNumber(item.measured)}`}
                  />
                )}
              </div>

              <div className="flex justify-between font-mono text-[10px] text-text-muted tabular-nums">
                <span>{isPh ? "5.0" : "0"}</span>
                <span>
                  {isPh
                    ? `BIS: ${item.acceptableMin}–${item.acceptableMax}`
                    : item.permissibleMax > item.acceptableMax
                    ? `Acceptable ${readingNumber(item.acceptableMax)} · Permissible ${readingNumber(item.permissibleMax)}`
                    : `BIS limit ${readingNumber(item.acceptableMax)}`}
                </span>
                <span>{readingNumber(domainMax)}</span>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

interface HistoricalTrendChartProps {
  years: number[];
  values: Array<number | null>;
  sampleCounts: Record<string, number>;
  label: string;
  unit: string;
  limitMax?: number;
  limitMin?: number;
}

export function HistoricalTrendChart({
  years,
  values,
  sampleCounts,
  label,
  unit,
  limitMax,
  limitMin,
}: HistoricalTrendChartProps) {
  const first = years[0];
  const last = years[years.length - 1];
  const [selectedYear, setSelectedYear] = useState<number | null>(null);

  if (first == null || last == null) return null;

  const byYear = new Map<number, number | null>();
  years.forEach((yr, idx) => byYear.set(yr, values[idx] ?? null));

  const fullYears = Array.from({ length: last - first + 1 }, (_, i) => first + i);
  const finite = fullYears
    .map((yr) => byYear.get(yr))
    .filter((v): v is number => v != null && Number.isFinite(v));

  if (finite.length === 0) {
    return <p className="py-3 text-sm text-text-secondary">No verified historical readings for {label}.</p>;
  }

  const width = 620;
  const height = 168;
  const pad = { top: 16, right: 18, bottom: 26, left: 46 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  const minCandidate = Math.min(...finite, ...(limitMin != null ? [limitMin] : []));
  const maxCandidate = Math.max(...finite, ...(limitMax != null ? [limitMax] : []));
  const span = Math.max(0.5, maxCandidate - minCandidate);
  const yMin = Math.max(0, minCandidate - span * 0.15);
  const yMax = maxCandidate + span * 0.15;

  const xOf = (idx: number) =>
    fullYears.length === 1 ? pad.left + innerW / 2 : pad.left + (idx / (fullYears.length - 1)) * innerW;
  const yOf = (val: number) => pad.top + innerH - ((val - yMin) / (yMax - yMin)) * innerH;

  const plotted = fullYears.map((yr, idx) => {
    const val = byYear.get(yr);
    return val != null && Number.isFinite(val) ? { yr, x: xOf(idx), y: yOf(val), val } : null;
  });

  const segments = buildSegments(plotted);
  const activePoint =
    plotted.find((pt) => pt?.yr === selectedYear) ??
    [...plotted].reverse().find((pt) => pt != null) ??
    null;

  return (
    <div className="space-y-2.5">
      {activePoint && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border-default bg-bg-secondary/45 px-3 py-2 text-xs tabular-nums">
          <span className="font-medium text-text-primary">
            {label} · <span className="font-mono">{activePoint.yr}</span>
          </span>
          <span className="font-mono text-text-secondary">
            <strong className="text-text-primary">
              {readingNumber(activePoint.val)}
              {unit ? ` ${unit}` : ""}
            </strong>
            {sampleCounts[String(activePoint.yr)] ? ` · ${sampleCounts[String(activePoint.yr)]} samples` : ""}
          </span>
        </div>
      )}

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-auto w-full select-none"
        role="img"
        aria-label={`${label} historical trend from ${first} to ${last}. Gaps indicate missing or quarantined years.`}
      >
        {[yMin, (yMin + yMax) / 2, yMax].map((tick, idx) => {
          const y = yOf(tick);
          return (
            <g key={idx}>
              <line
                x1={pad.left}
                x2={width - pad.right}
                y1={y}
                y2={y}
                stroke="rgb(var(--rgb-border-default))"
                strokeWidth="1"
              />
              <text x={pad.left - 8} y={y + 3.5} textAnchor="end" fontSize="10" fill="rgb(var(--rgb-text-muted))">
                {readingNumber(tick)}
              </text>
            </g>
          );
        })}

        {limitMax != null && limitMax >= yMin && limitMax <= yMax && (
          <g>
            <line
              x1={pad.left}
              x2={width - pad.right}
              y1={yOf(limitMax)}
              y2={yOf(limitMax)}
              stroke="rgb(var(--rgb-warning))"
              strokeDasharray="4 4"
              strokeWidth="1.2"
            />
            <text
              x={width - pad.right}
              y={yOf(limitMax) - 4}
              textAnchor="end"
              fontSize="9.5"
              fill="rgb(var(--rgb-warning))"
            >
              BIS {readingNumber(limitMax)}
            </text>
          </g>
        )}

        {limitMin != null && limitMin >= yMin && limitMin <= yMax && (
          <line
            x1={pad.left}
            x2={width - pad.right}
            y1={yOf(limitMin)}
            y2={yOf(limitMin)}
            stroke="rgb(var(--rgb-warning))"
            strokeDasharray="4 4"
            strokeWidth="1.2"
          />
        )}

        {segments.map((d, idx) => (
          <path
            key={idx}
            d={d}
            fill="none"
            stroke="rgb(var(--rgb-accent-primary))"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        ))}

        {fullYears.map((yr, idx) => {
          const pt = plotted[idx];
          const x = xOf(idx);
          const isSelected = activePoint?.yr === yr;
          return (
            <g key={yr}>
              <text x={x} y={height - 6} textAnchor="middle" fontSize="10" fill="rgb(var(--rgb-text-muted))">
                {yr}
              </text>
              {pt ? (
                <circle
                  cx={pt.x}
                  cy={pt.y}
                  r={isSelected ? 5 : 3.5}
                  fill="rgb(var(--rgb-accent-primary))"
                  stroke="rgb(var(--rgb-bg-card))"
                  strokeWidth="2"
                  className="cursor-pointer"
                  onMouseEnter={() => setSelectedYear(yr)}
                  onClick={() => setSelectedYear(yr)}
                />
              ) : (
                <circle
                  cx={x}
                  cy={pad.top + innerH}
                  r="2"
                  fill="rgb(var(--rgb-border-light))"
                />
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function ExtractionStageGauge({ pct }: { pct: number | null }) {
  if (pct == null || !Number.isFinite(pct)) return null;
  const maxScale = Math.max(150, Math.ceil(pct / 25) * 25);
  const pos = (v: number) => Math.max(0, Math.min(100, (v / maxScale) * 100));

  return (
    <div className="mt-2 space-y-1" aria-label={`Groundwater extraction stage ${readingNumber(pct)} percent`}>
      <div className="relative h-2 w-full overflow-hidden rounded-full bg-danger/25">
        <div className="absolute inset-y-0 left-0 bg-safe/45" style={{ width: `${pos(70)}%` }} />
        <div
          className="absolute inset-y-0 bg-warning/45"
          style={{ left: `${pos(70)}%`, width: `${Math.max(0, pos(90) - pos(70))}%` }}
        />
        <div
          className="absolute inset-y-0 bg-danger/45"
          style={{ left: `${pos(90)}%`, width: `${Math.max(0, pos(100) - pos(90))}%` }}
        />
        <span
          className="absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-text-primary ring-2 ring-bg-card"
          style={{ left: `${pos(pct)}%` }}
        />
      </div>
      <div className="flex justify-between font-mono text-[10px] text-text-muted tabular-nums">
        <span>0%</span>
        <span>70% Safe</span>
        <span>100% Over-Exploited</span>
        <span>{maxScale}%</span>
      </div>
    </div>
  );
}

export interface MineralTrendSeries {
  key: string;
  label: string;
  unit: string;
  acceptableMax: number;
  permissibleMax: number;
  acceptableMin?: number;
  points: Array<{ year: number; value: number | null; sampleCount: number }>;
  forecast?: {
    year: number;
    value: number | null;
    p10: number | null;
    p90: number | null;
    uncertaintyLabel?: string | null;
  };
}

interface MineralTrendForecastChartProps {
  scopeLabel: string;
  matchLevel: "district" | "state";
  series: MineralTrendSeries[];
}

export function MineralTrendForecastChart({ scopeLabel, matchLevel, series }: MineralTrendForecastChartProps) {
  const gradId = useId();
  const available = series.filter(
    (s) => s.points.filter((pt) => pt.value != null && Number.isFinite(pt.value)).length >= 2,
  );
  const preferredDefault =
    available.find(
      (s) =>
        (s.key === "tds" || s.key === "hardness") &&
        s.points.filter((pt) => pt.value != null && Number.isFinite(pt.value)).length >= 4,
    )?.key ??
    [...available].sort(
      (a, b) =>
        b.points.filter((pt) => pt.value != null).length - a.points.filter((pt) => pt.value != null).length,
    )[0]?.key ??
    "hardness";
  const [selectedKey, setSelectedKey] = useState<string>(preferredDefault);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  if (available.length === 0) return null;

  const active = available.find((s) => s.key === selectedKey) ?? available[0];
  const validHist = active.points.filter((pt): pt is { year: number; value: number; sampleCount: number } =>
    pt.value != null && Number.isFinite(pt.value),
  );
  const firstYear = validHist[0].year;
  const lastHist = validHist[validHist.length - 1];
  const hasForecast = active.forecast?.value != null && Number.isFinite(active.forecast.value);
  const forecastYear = hasForecast ? Math.max(active.forecast!.year, lastHist.year + 1) : lastHist.year;

  const histYears = Array.from({ length: lastHist.year - firstYear + 1 }, (_, i) => firstYear + i);
  const axisYears = hasForecast ? [...histYears, forecastYear] : histYears;

  const width = 680;
  const height = 214;
  const pad = { top: 20, right: 20, bottom: 30, left: 48 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  const isPh = active.acceptableMin != null;
  const numericVals: number[] = validHist.map((pt) => pt.value);
  if (hasForecast) {
    numericVals.push(active.forecast!.value!);
    if (active.forecast!.p10 != null) numericVals.push(active.forecast!.p10);
    if (active.forecast!.p90 != null) numericVals.push(active.forecast!.p90);
  }
  numericVals.push(active.acceptableMax);
  if (isPh && active.acceptableMin != null) numericVals.push(active.acceptableMin);

  const minVal = Math.min(...numericVals);
  const maxVal = Math.max(...numericVals);
  const span = Math.max(isPh ? 1.5 : 10, maxVal - minVal);
  const yMin = isPh ? Math.max(4, Math.floor((minVal - 0.5) * 2) / 2) : 0;
  const yMax = isPh ? Math.min(11, Math.ceil((maxVal + 0.5) * 2) / 2) : maxVal + span * 0.14;

  const xOfYear = (yr: number) => {
    const idx = axisYears.indexOf(yr);
    if (axisYears.length <= 1 || idx < 0) return pad.left + innerW / 2;
    return pad.left + (idx / (axisYears.length - 1)) * innerW;
  };
  const yOf = (val: number) => pad.top + innerH - ((val - yMin) / (yMax - yMin)) * innerH;

  const observedNodes = validHist.map((pt) => ({
    yr: pt.year,
    x: xOfYear(pt.year),
    y: yOf(pt.value),
    value: pt.value,
    sampleCount: pt.sampleCount,
    isForecast: false as const,
  }));

  const solidSegments: string[] = [];
  const gapBridges: string[] = [];
  const histAreas: string[] = [];
  let run: typeof observedNodes = [];
  const flushRun = () => {
    if (run.length >= 2) {
      const line = run.map((pt, i) => `${i === 0 ? "M" : "L"}${pt.x.toFixed(1)},${pt.y.toFixed(1)}`).join(" ");
      solidSegments.push(line);
      const base = (pad.top + innerH).toFixed(1);
      histAreas.push(`${line} L${run[run.length - 1].x.toFixed(1)},${base} L${run[0].x.toFixed(1)},${base} Z`);
    }
    run = [];
  };
  for (const node of observedNodes) {
    if (run.length > 0 && node.yr - run[run.length - 1].yr > 2) {
      const prev = run[run.length - 1];
      gapBridges.push(`M${prev.x.toFixed(1)},${prev.y.toFixed(1)} L${node.x.toFixed(1)},${node.y.toFixed(1)}`);
      flushRun();
    }
    run.push(node);
  }
  flushRun();

  const forecastNode = hasForecast
    ? {
        yr: forecastYear,
        x: xOfYear(forecastYear),
        y: yOf(active.forecast!.value!),
        value: active.forecast!.value!,
        p10: active.forecast!.p10,
        p90: active.forecast!.p90,
        uncertaintyLabel: active.forecast!.uncertaintyLabel,
        sampleCount: 0,
        isForecast: true as const,
      }
    : null;

  const interactiveNodes = [...observedNodes, ...(forecastNode ? [forecastNode] : [])];
  const focused =
    hoverIdx != null && hoverIdx < interactiveNodes.length
      ? interactiveNodes[hoverIdx]
      : interactiveNodes[interactiveNodes.length - 1];

  const firstVal = validHist[0].value;
  const deltaPct = firstVal > 0 ? ((lastHist.value - firstVal) / firstVal) * 100 : null;
  const trendLabel =
    deltaPct == null
      ? null
      : Math.abs(deltaPct) < 5
      ? `Stable since ${firstYear}`
      : `${deltaPct > 0 ? "↑" : "↓"} ${Math.abs(Math.round(deltaPct))}% (${firstYear}–${lastHist.year})`;

  const valueTone = (v: number) =>
    isPh
      ? v >= active.acceptableMin! && v <= active.acceptableMax
        ? "text-safe"
        : "text-danger"
      : v <= active.acceptableMax
      ? "text-safe"
      : v <= active.permissibleMax
      ? "text-warning"
      : "text-danger";

  const yTicks = [yMin, (yMin + yMax) / 2, yMax];
  const labelStride = axisYears.length > 10 ? 2 : 1;
  const lastHistX = xOfYear(lastHist.year);
  const lastHistY = yOf(lastHist.value);

  return (
    <section
      aria-labelledby="mineral-trends-heading"
      className="space-y-4 rounded-card border border-border-default bg-bg-card p-5 shadow-card sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="mineral-trends-heading" className="text-lg font-semibold text-text-primary">
            Minerals historical trend &amp; 1-year forecast
          </h2>
          <p className="mt-1 text-xs text-text-secondary">
            CGWB {scopeLabel} annual {matchLevel} median ({firstYear}–{lastHist.year})
            {hasForecast ? ` + ${forecastYear} ML forecast` : ""} · gaps indicate unsampled years
          </p>
        </div>

        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Select mineral trend">
          {available.map((item) => (
            <button
              key={item.key}
              type="button"
              aria-pressed={active.key === item.key}
              onClick={() => {
                setSelectedKey(item.key);
                setHoverIdx(null);
              }}
              className={`cursor-pointer rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                active.key === item.key
                  ? "border-accent-primary/60 bg-accent-primary/15 text-accent-primary"
                  : "border-border-default bg-bg-secondary text-text-secondary hover:text-text-primary"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {focused && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border-default bg-bg-secondary/50 px-3.5 py-2.5 text-xs tabular-nums">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="font-mono font-semibold text-text-primary">
              {focused.isForecast ? `${focused.yr} 1-Yr Forecast` : `${focused.yr} Median`}
            </span>
            <span className={`font-mono text-sm font-semibold ${valueTone(focused.value)}`}>
              {readingNumber(focused.value)} {active.unit === "pH" ? "pH" : active.unit}
            </span>
            {focused.isForecast && focused.p10 != null && focused.p90 != null && (
              <span className="font-mono text-text-secondary">
                [{readingNumber(focused.p10)}–{readingNumber(focused.p90)}]
                {focused.uncertaintyLabel ? ` · ${focused.uncertaintyLabel}` : ""}
              </span>
            )}
            {!focused.isForecast && focused.sampleCount > 0 && (
              <span className="text-text-muted">{focused.sampleCount} CGWB samples</span>
            )}
          </div>
          {trendLabel && (
            <span className="rounded-full border border-border-default bg-bg-card px-2.5 py-0.5 font-mono text-[11px] text-text-secondary">
              {trendLabel}
            </span>
          )}
        </div>
      )}

      <div className="w-full overflow-hidden">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="h-auto w-full select-none"
          role="img"
          aria-label={`${active.label} groundwater trend in ${scopeLabel} from ${firstYear} to ${lastHist.year}${hasForecast ? ` with ${forecastYear} forecast` : ""}.`}
          onMouseLeave={() => setHoverIdx(null)}
        >
          <defs>
            <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="rgb(var(--rgb-accent-primary))" stopOpacity="0.24" />
              <stop offset="100%" stopColor="rgb(var(--rgb-accent-primary))" stopOpacity="0.01" />
            </linearGradient>
          </defs>

          {yTicks.map((tick, idx) => {
            const y = yOf(tick);
            return (
              <g key={idx}>
                <line
                  x1={pad.left}
                  x2={width - pad.right}
                  y1={y}
                  y2={y}
                  stroke="rgb(var(--rgb-border-default))"
                  strokeWidth="1"
                />
                <text x={pad.left - 8} y={y + 3.5} textAnchor="end" fontSize="10" fill="rgb(var(--rgb-text-muted))">
                  {readingNumber(tick)}
                </text>
              </g>
            );
          })}

          {active.acceptableMax >= yMin && active.acceptableMax <= yMax && (
            <g>
              <line
                x1={pad.left}
                x2={width - pad.right}
                y1={yOf(active.acceptableMax)}
                y2={yOf(active.acceptableMax)}
                stroke="rgb(var(--rgb-safe))"
                strokeOpacity="0.65"
                strokeDasharray="4 4"
                strokeWidth="1.2"
              />
              <text
                x={pad.left + 6}
                y={Math.max(pad.top + 10, yOf(active.acceptableMax) - 4)}
                fontSize="9.5"
                fill="rgb(var(--rgb-safe))"
              >
                BIS {isPh ? `max ${active.acceptableMax}` : `Acceptable ${readingNumber(active.acceptableMax)}`}
              </text>
            </g>
          )}

          {isPh && active.acceptableMin != null && active.acceptableMin >= yMin && active.acceptableMin <= yMax && (
            <g>
              <line
                x1={pad.left}
                x2={width - pad.right}
                y1={yOf(active.acceptableMin)}
                y2={yOf(active.acceptableMin)}
                stroke="rgb(var(--rgb-safe))"
                strokeOpacity="0.65"
                strokeDasharray="4 4"
                strokeWidth="1.2"
              />
              <text
                x={pad.left + 6}
                y={yOf(active.acceptableMin) - 4}
                fontSize="9.5"
                fill="rgb(var(--rgb-safe))"
              >
                BIS min {active.acceptableMin}
              </text>
            </g>
          )}

          {!isPh && active.permissibleMax > active.acceptableMax && active.permissibleMax <= yMax && (
            <g>
              <line
                x1={pad.left}
                x2={width - pad.right}
                y1={yOf(active.permissibleMax)}
                y2={yOf(active.permissibleMax)}
                stroke="rgb(var(--rgb-warning))"
                strokeOpacity="0.65"
                strokeDasharray="4 4"
                strokeWidth="1.2"
              />
              <text
                x={width - pad.right - 4}
                y={Math.max(pad.top + 10, yOf(active.permissibleMax) - 4)}
                textAnchor="end"
                fontSize="9.5"
                fill="rgb(var(--rgb-warning))"
              >
                Permissible {readingNumber(active.permissibleMax)}
              </text>
            </g>
          )}

          {histAreas.map((d, idx) => (
            <path key={`ma-${idx}`} d={d} fill={`url(#${gradId})`} />
          ))}

          {gapBridges.map((d, idx) => (
            <path
              key={`mg-${idx}`}
              d={d}
              fill="none"
              stroke="rgb(var(--rgb-border-light))"
              strokeWidth="1.5"
              strokeDasharray="3 4"
            />
          ))}

          {solidSegments.map((d, idx) => (
            <path
              key={`ml-${idx}`}
              d={d}
              fill="none"
              stroke="rgb(var(--rgb-accent-primary))"
              strokeWidth="2.3"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          ))}

          {forecastNode && (
            <g>
              {forecastNode.p10 != null && forecastNode.p90 != null && (
                <>
                  <polygon
                    points={`${lastHistX.toFixed(1)},${lastHistY.toFixed(1)} ${forecastNode.x.toFixed(1)},${yOf(forecastNode.p90).toFixed(1)} ${forecastNode.x.toFixed(1)},${yOf(forecastNode.p10).toFixed(1)}`}
                    fill="rgb(var(--rgb-accent-primary))"
                    fillOpacity="0.16"
                  />
                  <line
                    x1={forecastNode.x}
                    x2={forecastNode.x}
                    y1={yOf(forecastNode.p90)}
                    y2={yOf(forecastNode.p10)}
                    stroke="rgb(var(--rgb-accent-primary))"
                    strokeWidth="2.4"
                    strokeOpacity="0.7"
                    strokeLinecap="round"
                  />
                </>
              )}
              <line
                x1={lastHistX}
                y1={lastHistY}
                x2={forecastNode.x}
                y2={forecastNode.y}
                stroke="rgb(var(--rgb-accent-primary))"
                strokeWidth="2"
                strokeDasharray="5 4"
              />
            </g>
          )}

          {interactiveNodes.map((node, idx) => {
            const isSelected = focused === node;
            return (
              <circle
                key={`${node.yr}-${node.isForecast ? "f" : "h"}`}
                cx={node.x}
                cy={node.y}
                r={isSelected ? 5.5 : node.isForecast ? 4.5 : 3.5}
                fill={node.isForecast ? "rgb(var(--rgb-bg-card))" : "rgb(var(--rgb-accent-primary))"}
                stroke={node.isForecast ? "rgb(var(--rgb-accent-primary))" : "rgb(var(--rgb-bg-card))"}
                strokeWidth={node.isForecast ? "2.4" : "1.8"}
                className="cursor-pointer"
                onMouseEnter={() => setHoverIdx(idx)}
                onClick={() => setHoverIdx(idx)}
              />
            );
          })}

          {axisYears.map((yr, idx) => {
            const isForecastTick = hasForecast && idx === axisYears.length - 1;
            const showLabel = isForecastTick || idx === 0 || idx === histYears.length - 1 || idx % labelStride === 0;
            if (!showLabel) return null;
            return (
              <text
                key={`yr-${yr}-${idx}`}
                x={xOfYear(yr)}
                y={height - 8}
                textAnchor={idx === 0 ? "start" : idx === axisYears.length - 1 ? "end" : "middle"}
                fontSize="10"
                fontWeight={isForecastTick ? "600" : "400"}
                fill={isForecastTick ? "rgb(var(--rgb-accent-primary))" : "rgb(var(--rgb-text-muted))"}
              >
                {isForecastTick ? `${yr}E` : yr}
              </text>
            );
          })}
        </svg>
      </div>
    </section>
  );
}
