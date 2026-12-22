import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  ExtractionStageGauge,
  HistoricalTrendChart,
  HourlyForecastChart,
  MineralTrendForecastChart,
  WaterRangeChart,
} from "@/components/ui/TrendCharts";

describe("interactive trend charts", () => {
  it("renders hourly AQI and temperature forecast chart with lowest-risk highlight band", () => {
    const hours = [
      { time: "2026-12-22T06:00", aqi: 185, temperature: 14.2, verdict: "CAUTION" as const },
      { time: "2026-12-22T07:00", aqi: 140, temperature: 15.8, verdict: "CAUTION" as const },
      { time: "2026-12-22T08:00", aqi: 92, temperature: 18.4, verdict: "SAFE" as const },
      { time: "2026-12-22T09:00", aqi: 88, temperature: 20.1, verdict: "SAFE" as const },
    ];
    const { rerender } = render(
      <HourlyForecastChart
        hours={hours}
        timezone="Asia/Kolkata"
        safeWindow={{ start: "2026-12-22T08:00", end: "2026-12-22T10:00", verdict: "SAFE" }}
        metric="aqi"
      />,
    );
    expect(screen.getByRole("img", { name: /4-hour AQI forecast ranging from 88 to 185/ })).toBeVisible();
    expect(screen.getByText("Best 2h")).toBeVisible();

    rerender(<HourlyForecastChart hours={hours} timezone="Asia/Kolkata" metric="temperature" />);
    expect(screen.getByRole("img", { name: /4-hour temperature forecast ranging from 14.2 to 20.1/ })).toBeVisible();
  });

  it("renders BIS limit comparison and 1-year p10-p90 range bars", () => {
    render(
      <WaterRangeChart
        items={[
          {
            key: "chloride",
            label: "Chloride",
            unit: "mg/L",
            measured: 280,
            forecast: 295,
            p10: 190,
            p90: 410,
            acceptableMax: 250,
            permissibleMax: 1000,
            uncertaintyLabel: "Mondrian Conformal",
          },
          {
            key: "ph",
            label: "pH",
            unit: "pH",
            measured: 7.4,
            forecast: 7.5,
            p10: 7.0,
            p90: 8.0,
            acceptableMin: 6.5,
            acceptableMax: 8.5,
            permissibleMax: 8.5,
          },
        ]}
      />,
    );
    expect(screen.getByRole("region", { name: /Measured chemistry versus 1-year forecast/ })).toBeVisible();
    expect(screen.getByText("Mondrian Conformal")).toBeVisible();
    expect(screen.getByText("BIS: 6.5–8.5")).toBeVisible();
  });

  it("breaks historical CPCB trend lines honestly across missing or quarantined years", () => {
    const { container } = render(
      <HistoricalTrendChart
        years={[2018, 2019, 2020, 2022, 2024]}
        values={[420, 480, 510, 560, 590]}
        sampleCounts={{ "2018": 12, "2019": 15, "2020": 14, "2022": 18, "2024": 20 }}
        label="TDS"
        unit="mg/L"
        limitMax={500}
      />,
    );
    expect(screen.getByRole("img", { name: /TDS historical trend from 2018 to 2024/ })).toBeVisible();
    // 2018-2020 is one segment (3 pts), 2021 missing, 2022 isolated, 2023 missing, 2024 isolated => 1 path
    expect(container.querySelectorAll("path")).toHaveLength(1);
    const circles = container.querySelectorAll("circle.cursor-pointer");
    expect(circles).toHaveLength(5);
    fireEvent.click(circles[0]);
    expect(screen.getByText(/420 mg\/L/)).toBeVisible();
  });

  it("renders IN-GRES extraction stage gauge", () => {
    render(<ExtractionStageGauge pct={123.2} />);
    expect(screen.getByLabelText("Groundwater extraction stage 123 percent")).toBeVisible();
  });

  it("renders multi-year minerals historical trend line chart with 1-year forecast cone", () => {
    render(
      <MineralTrendForecastChart
        scopeLabel="Central, Delhi"
        matchLevel="district"
        series={[
          {
            key: "tds",
            label: "TDS",
            unit: "mg/L",
            acceptableMax: 500,
            permissibleMax: 2000,
            points: [
              { year: 2016, value: 920, sampleCount: 8 },
              { year: 2018, value: 1080, sampleCount: 10 },
              { year: 2022, value: 1210, sampleCount: 12 },
              { year: 2024, value: 1257, sampleCount: 9 },
            ],
            forecast: { year: 2026, value: 1410, p10: 950, p90: 2100, uncertaintyLabel: "Empirical" },
          },
          {
            key: "chloride",
            label: "Chloride",
            unit: "mg/L",
            acceptableMax: 250,
            permissibleMax: 1000,
            points: [
              { year: 2016, value: 180, sampleCount: 8 },
              { year: 2024, value: 250, sampleCount: 9 },
            ],
            forecast: { year: 2026, value: 226, p10: 68, p90: 668, uncertaintyLabel: "Mondrian Conformal" },
          },
        ]}
      />,
    );
    expect(screen.getByRole("heading", { name: /Minerals historical trend/ })).toBeVisible();
    expect(screen.getByRole("img", { name: /TDS groundwater trend in Central, Delhi/ })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Chloride" }));
    expect(screen.getByRole("img", { name: /Chloride groundwater trend in Central, Delhi/ })).toBeVisible();
    expect(screen.getByText(/Mondrian Conformal/)).toBeVisible();
  });
});
