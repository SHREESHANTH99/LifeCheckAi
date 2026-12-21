import { z } from "zod";

const readingEvidence = {
  source: z.string().nullish(),
  observed_at: z.string().nullish(),
  model_valid_at: z.string().nullish(),
  fetched_at: z.string().nullish(),
};

export const CoordinatesSchema = z.object({
  lat: z.number(),
  lon: z.number(),
});

export const OverallSchema = z.object({
  verdict: z.enum(["SAFE", "CAUTION", "UNSAFE", "UNKNOWN"]).default("UNKNOWN"),
  color: z.enum(["green", "yellow", "red"]).optional(),
  summary: z.string().default("No summary available."),
});

export const AirQualitySchema = z.object({
  ...readingEvidence,
  aqi_basis: z.string().nullish(),
  station_name: z.string().nullish(),
  station_distance_km: z.number().nullish(),
  provenance: z.string().nullish(),
  aqi: z.number().nullable().optional(),
  category: z.string().default("Unknown"),
  dominant_pollutant: z.string().default(""),
  pollutants: z.record(
    z.string(),
    z.object({
      value: z.number().nullable().optional(),
      units: z.string().optional(),
    }).passthrough()
  ).default({}),
  level: z.string().default("Unknown"),
  safe: z.boolean().nullable().default(null),
  advice: z.string().default(""),
});

export const WeatherSchema = z.object({
  ...readingEvidence,
  temp_celsius: z.number().nullable().optional(),
  feels_like: z.number().nullable().optional(),
  humidity_percent: z.number().nullable().optional(),
  condition: z.string().default("Unknown"),
  uv_index: z.number().nullable().optional(),
  wind_speed: z.number().nullable().optional(),
  level: z.string().default("Unknown"),
  safe: z.boolean().nullable().default(null),
  advice: z.string().default(""),
});

export const PollenSchema = z.object({
  source: z.string().nullish(),
  missing_types: z.array(z.string()).default([]),
  types: z.record(
    z.string(),
    z.object({
      level: z.number().nullable().optional(),
      category: z.string().optional(),
    }).passthrough()
  ).default({}),
  level: z.string().default("Unknown"),
  advice: z.string().default(""),
});

export const AlertItemSchema = z.object({
  id: z.string().optional(),
  city: z.string(),
  type: z.string().optional(),
  source: z.string().nullable().optional(),
  level: z.string().optional(),
  category: z.enum(["air", "weather", "pollen", "uv", "water"]).optional(),
  severity: z.enum(["SAFE", "CAUTION", "UNSAFE", "critical", "high", "info", "warning"]).optional(),
  title: z.string().optional(),
  message: z.string().optional(),
  description: z.string().optional(),
  timestamp: z.union([z.string(), z.date()]).optional(),
});

export const SafetyDataSchema = z.object({
  city: z.string(),
  formatted_address: z.string().default(""),
  coordinates: CoordinatesSchema.nullable().optional(),
  geocoding: z.object({
    provider: z.string().optional(), match: z.string().optional(), source: z.string().optional(),
    state: z.string().nullish(), district: z.string().nullish(),
  }).nullish(),
  overall: OverallSchema,
  air_quality: AirQualitySchema,
  weather: WeatherSchema,
  pollen: PollenSchema,
  water: z.object({ state: z.string().nullish() }).nullish(),
  source: z.string().default("live"),
  cache_hit: z.boolean().default(false),
  assembled_at: z.string().nullish(),
  missing_signals: z.array(z.string()).default([]),
  data_incomplete: z.boolean().optional(),
  realtime_sync: z.string().optional(),
  composite_score: z.number().nullable().optional(),
  outdoor_score: z.number().nullable().optional(),
  water_baseline_score: z.number().nullable().optional(),
  bias_corrected: z.boolean().optional(),
  alerts: z.array(AlertItemSchema).default([]),
});

export type SafetyDataValidated = z.infer<typeof SafetyDataSchema>;

/**
 * Raw API transformer that normalizes differing backend field names (e.g. `air` vs `air_quality`)
 * before passing through Zod parsing.
 */
function record(raw: unknown): Record<string, unknown> {
  return raw && typeof raw === "object" && !Array.isArray(raw) ? raw as Record<string, unknown> : {};
}

export function parseSafetyResponse(raw: unknown): SafetyDataValidated {
  if (!raw || typeof raw !== "object") {
    throw new Error("Invalid payload format received from backend");
  }

  const payload = record(raw);
  const airSource = record(payload.air_quality ?? payload.air);
  const weatherSource = record(payload.weather);
  const pollenSource = record(payload.pollen);
  const overall = record(payload.overall);
  const coordinates = record(payload.coordinates);

  const normalized = {
    city: payload.city,
    formatted_address: payload.formatted_address || payload.city || "",
    coordinates: CoordinatesSchema.safeParse({
      lat: coordinates.lat ?? coordinates.latitude,
      lon: coordinates.lon ?? coordinates.longitude,
    }).data ?? null,
    geocoding: payload.geocoding,
    water: payload.water,
    assembled_at: payload.assembled_at,
    missing_signals: payload.missing_signals,
    overall: {
      verdict: typeof overall.verdict === "string" ? overall.verdict.toUpperCase() : "UNKNOWN",
      color: overall.color,
      summary: overall.summary || "No summary available.",
    },
    air_quality: {
      ...airSource,
      aqi: typeof airSource.aqi === "number" ? airSource.aqi : null,
      category: airSource.category || airSource.status || "Unknown",
      dominant_pollutant: airSource.dominant_pollutant || "",
      pollutants: airSource.pollutants || {},
      level: airSource.level || airSource.status || "Unknown",
      safe: typeof airSource.safe === "boolean" ? airSource.safe : null,
      advice: airSource.advice || "",
    },
    weather: {
      ...weatherSource,
      temp_celsius: typeof weatherSource.temp_celsius === "number" ? weatherSource.temp_celsius : (typeof weatherSource.temp === "number" ? weatherSource.temp : null),
      feels_like: typeof weatherSource.feels_like === "number" ? weatherSource.feels_like : null,
      humidity_percent: typeof weatherSource.humidity_percent === "number" ? weatherSource.humidity_percent : (typeof weatherSource.humidity === "number" ? weatherSource.humidity : null),
      condition: weatherSource.condition || "Unknown",
      uv_index: typeof weatherSource.uv_index === "number" ? weatherSource.uv_index : null,
      wind_speed: typeof weatherSource.wind_speed === "number" ? weatherSource.wind_speed : null,
      level: weatherSource.level || weatherSource.status || "Unknown",
      safe: typeof weatherSource.safe === "boolean" ? weatherSource.safe : null,
      advice: weatherSource.advice || "",
    },
    pollen: {
      types: pollenSource.types ?? {},
      source: pollenSource.source,
      missing_types: pollenSource.missing_types,
      level: pollenSource.level || "Unknown",
      advice: pollenSource.availability_note || pollenSource.advice || "",
    },
    source: payload.source || "live",
    cache_hit: Boolean(payload.cache_hit),
    data_incomplete: payload.data_incomplete,
    realtime_sync: payload.realtime_sync,
    composite_score: payload.composite_score,
    outdoor_score: payload.outdoor_score,
    water_baseline_score: payload.water_baseline_score,
    bias_corrected: payload.bias_corrected,
    alerts: Array.isArray(payload.alerts) ? payload.alerts : [],
  };

  return SafetyDataSchema.parse(normalized);
}
