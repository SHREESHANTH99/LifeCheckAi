import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DomesticWaterExperience } from "@/components/water/DomesticWaterExperience";
import { domesticWaterSchema, getDomesticWater, type DomesticAssessment, type DomesticWater } from "@/lib/api/domesticWater";

const observed = {
  aquifer_pas_name: "Alluvium", aquifer_mas_name: "Older Alluvium", latest_gwl_m: 12.4,
  gwl_depletion_slope_m_per_yr: 0.4, rainfall_departure_pct: -8,
};
const untested = [
  "Nitrate (absent in CGWB export)", "Fluoride (absent in CGWB export)",
  "E. coli / Total Coliform (not tested in CGWB groundwater)",
];

function assessment(status: DomesticAssessment["status"], effect: string): DomesticAssessment {
  return { status, effects: [effect], hardness_band: "Severely Hard", breached_params: [],
    borderline_params: [], untested_critical_params: [] };
}

function report(city = "Delhi"): DomesticWater {
  const drinking = { ...assessment("exceeds_limits", "TDS exceeds the permissible limit."), untested_critical_params: untested };
  return {
    city, latitude: 28.6139, longitude: 77.209, nearest_station_km: 0.302, spatial_confidence: "high",
    resolved_place: city, resolution_source: "open_meteo", coverage_mode: "local_station", coverage_advisory: null,
    station: {
      ...observed, station_key: "delhi|central|well1", station_name: "Central Delhi Well",
      district: "Central Delhi", state: "Delhi", latitude: 28.614, longitude: 77.21, distance_km: 0.302,
      sample_date: "2025-01-18", dataset: "CGWB", source_type: "groundwater",
    },
    hydrogeology: { ...observed, aquifer_pas_code: "AL", rainfall_as_of: "2026-12-11", rainfall_use: "seasonal_context_only" },
    readings: {
      hardness: { value: 420, unit: "mg/L as CaCO3", basis: "local_idw", stations_used: 3, unit_note: null,
        source_station_count: 3, source_station_distances_km: [0.302, 2, 3] },
      tds: { value: 2350, unit: "mg/L", basis: "local_idw", stations_used: 3, unit_note: null,
        source_station_count: 3, source_station_distances_km: [0.302, 2, 3] },
      iron: { value: 1.2, unit: "mg/L", basis: "local_idw", stations_used: 2, unit_note: null,
        source_station_count: 2, source_station_distances_km: [0.302, 2] },
      alkalinity: { value: 180, unit: "mg/L as CaCO3", basis: "local_idw", stations_used: 2, unit_note: null,
        source_station_count: 2, source_station_distances_km: [0.302, 2] },
    },
    forecasts: {
      hardness: { forecast_method: "lightgbm_1yr", forecast_year: 2027, value: 450, unit: "mg/L as CaCO3", p10: 300, p90: 620,
        forecast_note: "The interval uses empirical temporal-holdout residuals.",
        shap_drivers: [{ feature: "lag1_val", impact: 0.43, direction: "increases_estimate", scale: "log1p" }] },
      alkalinity: { forecast_method: "persistence_fallback", forecast_year: 2027, value: 180, unit: "mg/L as CaCO3",
        p10: null, p90: null, forecast_note: "The alkalinity model missed persistence on temporal holdout.", shap_drivers: [] },
      iron: { forecast_method: "insufficient_local_history", forecast_year: 2027, value: null, unit: "mg/L",
        p10: null, p90: null, forecast_note: "Iron requires measured history within 15 km.", shap_drivers: [] },
    },
    current_conditions: {
      drinking, bathing: assessment("high", "Soap scum is possible."), laundry: assessment("high", "Rust stains are possible."),
      appliances: assessment("high", "Scale can build up on heating elements."),
    },
    future_outlook: {
      drinking, bathing: assessment("moderate", "Mineral deposits may persist."), laundry: assessment("high", "Rust stains may persist."),
      appliances: assessment("high", "Scaling may persist next year."),
    },
    recommended_treatment: [
      { priority: 1, treatment: "Whole-House Water Softener", reason: "Hardness 420 mg/L as CaCO3 exceeds 200 mg/L.", note: null },
    ],
    nearby_surface_river: {
      source_type: "surface_river", dataset: "CPCB", sample_year: 2024, station_name: "Yamuna monitoring site", station_code: "Y-12",
      distance_km: 4.2, dissolved_oxygen_min_mg_l: 4.2, dissolved_oxygen_max_mg_l: 6,
      bod_min_mg_l: 1, bod_max_mg_l: 3, fecal_coliform_min_mpn_per_100_ml: 120, fecal_coliform_max_mpn_per_100_ml: 145,
    },
    drinking_standard: "BIS IS 10500:2012 (Amendments 1–4, reaffirmed 2023)",
    notes: [],
  };
}

afterEach(() => vi.unstubAllGlobals());

describe("domestic borewell conditions", () => {
  it("renders current and future assessments, treatment, tested values, and forecast methods", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(report())));
    render(<DomesticWaterExperience initialCity="Delhi" />);
    await screen.findByRole("heading", { name: "Delhi" });

    const tab = screen.getByRole("tab", { name: /Drinking/ });
    expect(tab).toHaveAttribute("aria-selected", "true");
    expect(within(screen.getByRole("tabpanel")).getAllByText("TDS exceeds the permissible limit.")).toHaveLength(2);

    fireEvent.keyDown(tab, { key: "ArrowRight" });
    expect(screen.getByRole("tab", { name: /Bathing/ })).toHaveFocus();
    expect(within(screen.getByRole("tabpanel")).getByText("Soap scum is possible.")).toBeVisible();
    expect(within(screen.getByRole("tabpanel")).getByText("Mineral deposits may persist.")).toBeVisible();
    for (const [name, effect] of [["Laundry", "Rust stains are possible."], ["Appliances", "Scale can build up on heating elements."]]) {
      fireEvent.click(screen.getByRole("tab", { name: new RegExp(name) }));
      expect(within(screen.getByRole("tabpanel")).getByText(effect)).toBeVisible();
    }

    expect(screen.getByText("Whole-House Water Softener")).toBeVisible();
    expect(screen.getByText("Hardness 420 mg/L as CaCO3 exceeds 200 mg/L.")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Not Tested in This CGWB Sample" })).toBeVisible();
    untested.forEach(item => expect(screen.getByText(item)).toBeVisible());
    const table = within(screen.getByRole("table"));
    expect(table.getByText("ML 1-Yr")).toBeVisible();
    expect(table.getByText("Measured Baseline")).toBeVisible();
    expect(table.getByText("Local History Required")).toBeVisible();
    expect(screen.getByText("Seasonal Recharge Context")).toBeVisible();
    expect(screen.getByText("Dropping · 0.4 m/yr")).toBeVisible();
    const river = within(screen.getByRole("complementary", { name: /Surface River/ }));
    expect(river.getByText("Yamuna monitoring site", { exact: false })).toBeVisible();
    expect(river.getByText("120–145 MPN/100 mL")).toBeVisible();
    expect(table.queryByText("120–145 MPN/100 mL")).toBeNull();
  });

  it("omits the surface river section when the response has no river context", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ ...report(), nearby_surface_river: null })));
    render(<DomesticWaterExperience initialCity="Delhi" />);
    await screen.findByRole("heading", { name: "Delhi" });
    expect(screen.queryByRole("complementary", { name: /Surface River/ })).toBeNull();
    expect(screen.queryByRole("region", { name: "BIS exceedance risk probabilities" })).toBeNull();
  });

  it("shows calibrated exceedance alongside the untested drinking-water parameters", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({
      ...report(),
      exceedance_probabilities: {
        tds_gt_500: { probability: 0.73, label: "TDS > 500 mg/L", threshold_mg_l: 500, evidence_mode: "local_station" },
      },
    })));
    render(<DomesticWaterExperience initialCity="Delhi" />);
    const risks = await screen.findByRole("region", { name: "BIS exceedance risk probabilities" });
    expect(within(risks).getByRole("meter", { name: "TDS > 500 mg/L" })).toHaveAttribute("value", "0.73");
    expect(within(risks).getByText("73%")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Not Tested in This CGWB Sample" })).toBeVisible();
  });

  it.each([404, 422, 503])("shows an honest error for HTTP %s", async status => {
    const fetchMock = vi.fn().mockResolvedValueOnce(new Response(null, { status })).mockResolvedValueOnce(Response.json(report()));
    vi.stubGlobal("fetch", fetchMock);
    render(<DomesticWaterExperience initialCity="Delhi" />);
    if (status === 503) {
      expect(await screen.findByRole("alert")).toHaveTextContent("Borewell data is temporarily unavailable.");
      expect(screen.queryByRole("table")).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: "Retry" }));
      expect(await screen.findByRole("heading", { name: "Delhi" })).toBeVisible();
      expect(fetchMock).toHaveBeenCalledTimes(2);
    } else {
      expect(await screen.findByRole("alert")).toHaveTextContent("No matching location in India.");
      expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
      expect(screen.queryByRole("table")).toBeNull();
    }
  });

  it("aborts earlier requests and ignores late responses even if fetch still resolves them", async () => {
    const complete = new Map<string, (response: Response) => void>();
    const signals = new Map<string, AbortSignal | null | undefined>();
    vi.stubGlobal("fetch", vi.fn((url: string, options: RequestInit) => new Promise<Response>(resolve => {
      const params = new URL(url).searchParams;
      const city = params.get("city") ?? "";
      complete.set(city, resolve);
      signals.set(city, options.signal);
    })));

    render(<DomesticWaterExperience initialCity="Delhi" />);
    await waitFor(() => expect(complete.has("Delhi")).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "Bengaluru" }));
    await waitFor(() => expect(complete.has("Bengaluru")).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "Jaipur" }));
    await waitFor(() => expect(complete.has("Jaipur")).toBe(true));
    expect(signals.get("Delhi")?.aborted).toBe(true);
    expect(signals.get("Bengaluru")?.aborted).toBe(true);

    await act(async () => complete.get("Bengaluru")?.(Response.json(report("Bengaluru"))));
    expect(screen.queryByRole("heading", { name: "Bengaluru" })).toBeNull();
    await act(async () => complete.get("Jaipur")?.(Response.json(report("Jaipur"))));
    expect(await screen.findByRole("heading", { name: "Jaipur" })).toBeVisible();
    await act(async () => complete.get("Delhi")?.(Response.json(report("Delhi"))));
    expect(screen.queryByRole("heading", { name: "Delhi" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Jaipur" })).toBeVisible();
  });

  it("renders Phase 2 and Phase 3 hotspots, geogenic screening, IN-GRES, JJM, and Mondrian conformal fields", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({
      ...report("Lucknow"),
      forecasts: {
        ...report("Lucknow").forecasts,
        chloride: {
          forecast_method: "lightgbm_1yr", forecast_year: 2027, value: 85, unit: "mg/L", p10: 40, p90: 145,
          forecast_note: "Geophysical v4 with Mondrian conformal interval.",
          forecast_regime: "geophysical_v4", uncertainty_method: "mondrian_conformal",
          shap_drivers: [{ feature: "coast_distance_km", impact: -0.18, direction: "decreases_estimate", scale: "log1p" }],
        },
      },
      cgwb_2025_hotspots: [{
        parameter: "nitrate", bis_threshold: 45, unit: "mg/L", wells_within_25km: 3,
        nearest_distance_km: 6.4, nearest_location: "Alambagh", nearest_district: "Lucknow",
        nearest_value: 68, max_value_within_25km: 92, sample_season: "Pre-Monsoon 2024",
        source_report: "CGWB Annual Ground Water Quality Report 2025 (Annexures)",
      }],
      regional_screening_risks: {
        nitrate_gt_45: {
          parameter: "nitrate", label: "Nitrate > 45 mg/L", threshold: 45, unit: "mg/L",
          screening_probability: 0.62, risk_band: "elevated", district_cv_roc_auc: 0.7808,
          top_drivers: ["bio15_precip_seasonality", "ingres_stage_of_extraction_pct"],
          method_note: "Regional screening only.",
        },
      },
      ingres_extraction_context: {
        assessment_year: 2025, state: "Uttar Pradesh", district: "Lucknow", match_level: "district",
        stage_of_extraction_pct: 68.11, extraction_category: "Safe", stressed_units_pct: 12.5,
        over_exploited_units: 1, critical_units: 0, safe_units: 7, total_assessment_units: 8,
        source: "CGWB National Compilation on Dynamic Ground Water Resources of India, 2025 (IN-GRES)",
      },
      jjm_rural_supply_context: {
        state: "Uttar Pradesh", financial_year: "2024-25", lab_samples_tested: 781097,
        ftk_samples_tested: 120000, samples_contaminated: 2406, remedial_actions_taken: 2300,
        contamination_rate_pct: 0.308, remedial_coverage_pct: 95.6,
        up_ecoli_contamination_rate_pct: 0.438, up_total_coliform_contamination_rate_pct: 0.618,
        source: "JJM WQMIS Parliamentary Annex (Q1859 & Q6317)",
        scope_note: "State-level rural public drinking-water lab summary; does not replace a household microbial test.",
      },
    })));
    render(<DomesticWaterExperience initialCity="Lucknow" />);
    await screen.findByRole("heading", { name: "Lucknow" });
    expect(screen.getByText(/IN-GRES 2025 Extraction Stage/)).toBeVisible();
    expect(screen.getByText("68.11%")).toBeVisible();
    const screening = screen.getByRole("region", { name: "Regional geogenic screening risk" });
    expect(within(screening).getByText("Nitrate > 45 mg/L")).toBeVisible();
    expect(within(screening).getByText("62%")).toBeVisible();
    expect(screen.getByRole("region", { name: "Verified CGWB 2025 exceedances within 25 km" })).toHaveTextContent("Alambagh");
    expect(screen.getByRole("complementary", { name: /Rural public supply context/ })).toHaveTextContent("E. coli 0.438%");
    expect(within(screen.getByRole("table")).getByText(/Mondrian Conformal/)).toBeVisible();
  });

  it("round-trips coordinate queries and rejects undeclared response fields", async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json({ ...report(), city: null }));
    vi.stubGlobal("fetch", fetchMock);
    const result = await getDomesticWater({ lat: 28.6, lon: 77.2 });
    expect(result.city).toBeNull();
    const url = new URL(fetchMock.mock.calls[0][0]);
    expect(Object.fromEntries(url.searchParams)).toEqual({ lat: "28.6", lon: "77.2" });
    expect(domesticWaterSchema.safeParse({ ...report(), fabricated_confidence: 99 }).success).toBe(false);
  });

  it("selects a PIN suggestion with the keyboard and shows the regional advisory", async () => {
    const advice = "Nearest verified monitoring well 223.4 km away. Confirm with a local TDS and hardness test.";
    const fetchMock = vi.fn(async (url: string) => {
      const request = new URL(url);
      if (request.pathname.endsWith("location-suggestions")) {
        expect(request.searchParams.get("q")).toBe("19400");
        return Response.json({ suggestions: [{
          city: "Leh", formatted_address: "194101 · Leh", postal_code: "194101", resolution_source: "india_post",
        }] });
      }
      if (request.searchParams.get("city") === "194101") {
        return Response.json({ ...report("Leh"), coverage_mode: "nearest_regional_fallback", coverage_advisory: advice });
      }
      return Response.json(report());
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<DomesticWaterExperience initialCity="Delhi" />);
    const input = screen.getByRole("combobox");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "19400" } });
    await screen.findByRole("option", { name: /Leh/ });
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByRole("complementary", { name: "Regional groundwater coverage" })).toHaveTextContent(advice);
  });

  it("requests groundwater using browser coordinates", async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json(report()));
    vi.stubGlobal("fetch", fetchMock);
    const oldPosition = Object.getOwnPropertyDescriptor(navigator, "geolocation");
    Object.defineProperty(navigator, "geolocation", { configurable: true, value: {
      getCurrentPosition: (success: PositionCallback) => success({ coords: { latitude: 34.16, longitude: 77.58 } } as GeolocationPosition),
    } });
    try {
      render(<DomesticWaterExperience initialCity="Delhi" />);
      fireEvent.click(screen.getByRole("button", { name: "Use my location" }));
      await waitFor(() => expect(fetchMock.mock.calls.some(([url]) =>
        new URL(url).searchParams.get("lat") === "34.16" && new URL(url).searchParams.get("lon") === "77.58",
      )).toBe(true));
    } finally {
      if (oldPosition) Object.defineProperty(navigator, "geolocation", oldPosition);
      else Reflect.deleteProperty(navigator, "geolocation");
    }
  });
});
