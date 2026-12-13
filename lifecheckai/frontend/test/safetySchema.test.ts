import { describe, it, expect } from "vitest";
import { parseSafetyResponse } from "@/lib/api/schemas/safety";
import { formatForecastTime } from "@/lib/forecast";

describe("SafetyDataSchema Zod Parsing", () => {
  it("validates and normalizes complete backend payload", () => {
    const rawPayload = {
      city: "Mumbai",
      formatted_address: "Mumbai, Maharashtra, India",
      coordinates: { lat: 19.076, lon: 72.8777 },
      overall: { verdict: "CAUTION", summary: "Moderate conditions" },
      air: { aqi: 110, status: "Moderate", dominant_pollutant: "PM10" },
      weather: { temp: 32, humidity: 75, condition: "Humid" },
      pollen: { level: "Low", types: { grass: { level: 1, category: "Low" } } },
      source: "live",
      cache_hit: false,
    };

    const validated = parseSafetyResponse(rawPayload);

    expect(validated.city).toBe("Mumbai");
    expect(validated.overall.verdict).toBe("CAUTION");
    expect(validated.air_quality.aqi).toBe(110);
    expect(validated.weather.temp_celsius).toBe(32);
    expect(validated.weather.humidity_percent).toBe(75);
    expect(validated.pollen.level).toBe("Low");
  });

  it("handles missing optional fields defensively", () => {
    const minimalPayload = {
      city: "Chennai",
    };

    const validated = parseSafetyResponse(minimalPayload);

    expect(validated.city).toBe("Chennai");
    expect(validated.overall.verdict).toBe("UNKNOWN");
    expect(validated.air_quality.aqi).toBeNull();
    expect(validated.weather.condition).toBe("Unknown");
  });

  it("throws Zod parse error when payload is not an object", () => {
    expect(() => parseSafetyResponse(null)).toThrow();
  });

  it("preserves genuine zero readings and provider evidence without inventing coordinates", () => {
    const result = parseSafetyResponse({
      city: "Delhi",
      coordinates: { lat: 28.61 },
      air: { aqi: 0, category: "Good", source: "open_meteo", aqi_basis: "particulate_estimate", model_valid_at: "2026-12-11T23:00:00+05:30" },
      weather: { temp: 0, uv_index: 0 },
      pollen: { level: "None", types: { tree: { level: 0 }, grass: { level: null } }, missing_types: ["grass"] },
    });
    expect(result.coordinates).toBeNull();
    expect(result.air_quality).toMatchObject({ aqi: 0, source: "open_meteo", aqi_basis: "particulate_estimate", safe: null });
    expect(result.weather).toMatchObject({ temp_celsius: 0, uv_index: 0 });
    expect(result.pollen.types).toMatchObject({ tree: { level: 0 }, grass: { level: null } });
  });

  it("shows the same India date across midnight for offset and provider-local forecasts", () => {
    const midnight = formatForecastTime("2026-12-12T00:30", "Asia/Kolkata", true);
    expect(midnight).toContain("12 Dec");
    expect(formatForecastTime("2026-12-11T19:00:00Z", "Asia/Kolkata", true)).toBe(midnight);
  });
});
