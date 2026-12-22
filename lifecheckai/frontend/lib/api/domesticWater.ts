import { z } from "zod";
import { apiClient } from "@/lib/api/client";

const parameter = z.enum([
  "ph", "tds", "hardness", "chloride", "sulphate", "alkalinity", "iron",
  "arsenic", "uranium_raw_ug_l", "magnesium", "nitrate", "fluoride", "e_coli", "total_coliform",
]);
const unit = z.enum(["pH", "mg/L", "mg/L as CaCO3", "µg/L", "MPN/100 mL"]);
const numberOrNull = z.number().nullable();
const textOrNull = z.string().nullable();
const dateOrNull = z.iso.date().nullable();
const basinContext = {
  aquifer_pas_name: textOrNull,
  aquifer_mas_name: textOrNull,
  latest_gwl_m: numberOrNull,
  gwl_depletion_slope_m_per_yr: numberOrNull,
  rainfall_departure_pct: numberOrNull,
};
const point = { latitude: z.number(), longitude: z.number() };

const assessment = z.strictObject({
  status: z.enum([
    "meets_tested_limits", "permissible_only", "exceeds_limits", "insufficient_data", "low", "moderate", "high",
  ]),
  hardness_band: z.enum(["Soft", "Moderately Hard", "Hard", "Very Hard", "Severely Hard"]).nullable(),
  effects: z.array(z.string()),
  breached_params: z.array(parameter),
  borderline_params: z.array(parameter),
  untested_critical_params: z.array(z.string()),
});
const assessments = z.strictObject({
  drinking: assessment, bathing: assessment, laundry: assessment, appliances: assessment,
});

export const domesticWaterSchema = z.strictObject({
  ...point,
  city: textOrNull,
  resolved_place: textOrNull,
  resolution_source: z.enum(["google", "open_meteo", "cgwb_gazetteer", "offline_capital", "coordinate_input", "india_post"]),
  nearest_station_km: z.number(),
  coverage_mode: z.enum(["local_station", "nearby_station", "nearest_regional_fallback"]),
  coverage_advisory: textOrNull,
  spatial_confidence: z.enum(["low", "medium", "high"]),
  sample_age_days: z.int().min(0).nullish(),
  station: z.strictObject({
    ...point,
    ...basinContext,
    station_key: z.string(),
    station_name: z.string(),
    district: z.string(),
    state: z.string(),
    sample_date: z.iso.date(),
    distance_km: z.number(),
    source_type: z.literal("groundwater"),
    dataset: z.literal("CGWB"),
  }),
  hydrogeology: z.strictObject({
    ...basinContext,
    aquifer_pas_code: textOrNull,
    rainfall_as_of: dateOrNull,
    rainfall_use: z.literal("seasonal_context_only"),
  }),
  readings: z.partialRecord(parameter, z.strictObject({
    value: numberOrNull,
    unit,
    basis: z.enum(["local_idw", "nearest_station", "unavailable"]),
    stations_used: z.int().min(0).max(5),
    source_station_count: z.int().min(0).max(5),
    source_station_distances_km: z.array(z.number()),
    unit_note: textOrNull,
  })),
  forecasts: z.partialRecord(parameter, z.strictObject({
    forecast_method: z.enum(["lightgbm_1yr", "persistence_fallback", "insufficient_local_history", "unavailable"]),
    forecast_note: z.string(),
    forecast_year: z.int(),
    value: numberOrNull,
    unit,
    p10: numberOrNull,
    p90: numberOrNull,
    forecast_regime: z.enum(["monitored_residual", "spatial_rfsi", "persistence_fallback", "legacy_v2"]).nullable().optional(),
    uncertainty_method: z.enum(["split_cqr", "empirical_residual"]).nullable().optional(),
    shap_drivers: z.array(z.strictObject({
      feature: z.string(),
      impact: z.number(),
      direction: z.enum(["increases_estimate", "decreases_estimate"]),
      scale: z.literal("log1p"),
    })),
  })),
  exceedance_probabilities: z.partialRecord(
    z.enum(["hardness_gt_200", "tds_gt_500", "chloride_gt_250", "iron_gt_0_3"]),
    z.strictObject({
      probability: z.number().min(0).max(1),
      threshold_mg_l: z.number().positive(),
      label: z.string(),
      evidence_mode: z.enum(["local_station", "nearby_station"]),
    }),
  ).optional(),
  current_conditions: assessments,
  future_outlook: assessments,
  recommended_treatment: z.array(z.strictObject({
    priority: z.int(),
    treatment: z.enum([
      "Whole-House Water Softener", "Inline Shower/Tap Hardness Filter", "Iron Removal Filter", "RO Purifier", "UV + UF Purifier",
    ]),
    reason: z.string(),
    note: textOrNull,
  })),
  nearby_surface_river: z.strictObject({
    source_type: z.literal("surface_river"),
    dataset: z.literal("CPCB"),
    sample_year: z.literal(2024),
    station_name: z.string(),
    station_code: z.string(),
    distance_km: z.number(),
    dissolved_oxygen_min_mg_l: numberOrNull,
    dissolved_oxygen_max_mg_l: numberOrNull,
    bod_min_mg_l: numberOrNull,
    bod_max_mg_l: numberOrNull,
    fecal_coliform_min_mpn_per_100_ml: numberOrNull,
    fecal_coliform_max_mpn_per_100_ml: numberOrNull,
  }).nullable(),
  drinking_standard: z.literal("BIS IS 10500:2012 (Amendments 1–4, reaffirmed 2023)"),
  notes: z.array(z.string()),
});

export type DomesticWater = z.infer<typeof domesticWaterSchema>;
export type DomesticParameter = z.infer<typeof parameter>;
export type DomesticAssessment = z.infer<typeof assessment>;
export type DomesticWaterQuery = { city: string; lat?: never; lon?: never } | { city?: never; lat: number; lon: number };

export async function getDomesticWater(query: DomesticWaterQuery, signal?: AbortSignal): Promise<DomesticWater> {
  const response = await apiClient<unknown>("/api/water/domestic-impact", { params: query, signal });
  return domesticWaterSchema.parse(response);
}
