import type { DomesticParameter } from "@/lib/api/domesticWater";

export const parameterLabels: Record<DomesticParameter, string> = {
  hardness: "Hardness",
  tds: "Total dissolved solids (TDS)",
  ph: "pH",
  chloride: "Chloride",
  iron: "Iron",
  sulphate: "Sulphate",
  alkalinity: "Alkalinity",
  magnesium: "Magnesium",
  arsenic: "Arsenic",
  uranium_raw_ug_l: "Uranium",
  nitrate: "Nitrate",
  fluoride: "Fluoride",
  e_coli: "E. coli",
  total_coliform: "Total coliform",
};

const largeFormat = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const mediumFormat = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const traceFormat = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 });
const stationDate = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: "UTC" });

export function readingNumber(value: number) {
  const abs = Math.abs(value);
  if (abs >= 100) return largeFormat.format(value);
  if (abs >= 1 || abs === 0) return mediumFormat.format(value);
  return traceFormat.format(value);
}

export function displayDate(date: string) {
  return stationDate.format(new Date(date));
}

export function showReading(value: number | null | undefined, unit: string) {
  if (value == null) return "Unavailable";
  return unit === "pH" ? readingNumber(value) : `${readingNumber(value)} ${unit}`;
}

export const featureLabels: Record<string, string> = {
  lat: "Latitude",
  lon: "Longitude",
  aquifer_pas_code: "Principal aquifer",
  aquifer_mas_name: "Major aquifer",
  state: "State",
  month: "Month",
  is_post_monsoon: "Post-monsoon season",
  latest_gwl_m: "Latest water-table depth",
  gwl_depletion_slope_m_per_yr: "Water-table trend",
  lag1_val: "Most recent earlier annual reading",
  lag2_val: "Second-most-recent annual reading",
  yoy_delta: "Historical year-over-year change",
  years_since_lag1: "Years since previous reading",
  lag1_ec: "Earlier electrical conductivity",
  lag1_ph: "Earlier pH",
  idw5_other_stations: "Nearby station readings",
  coast_distance_km: "Distance to coastline",
  is_coastal_50km: "Within 50 km of coast",
  soil_ph_top: "Topsoil pH (0–5 cm)",
  soil_ph_sub: "Subsoil pH (15–30 cm)",
  soil_clay_g_kg: "Soil clay content",
  soil_sand_g_kg: "Soil sand content",
  soil_silt_g_kg: "Soil silt content",
  soil_soc_dg_kg: "Soil organic carbon",
  soil_cec_mmol_kg: "Soil cation exchange capacity",
  soil_bdod_cg_cm3: "Soil bulk density",
  soil_nitrogen_cg_kg: "Soil nitrogen",
  elevation_m: "Elevation",
  terrain_relief_25km_m: "25 km terrain relief",
  local_slope_m_per_km: "Local terrain slope",
  bio01_mean_temp_c: "Annual mean temperature",
  bio04_temp_seasonality: "Temperature seasonality",
  bio05_max_temp_warmest_c: "Warmest-month max temperature",
  bio12_annual_precip_mm: "Annual precipitation",
  bio15_precip_seasonality: "Precipitation seasonality",
  bio18_warmest_qtr_precip_mm: "Warmest-quarter precipitation",
  aridity_demartonne: "Aridity index",
  imd_clim_annual_rain_mm: "IMD annual rainfall climatology",
  imd_clim_monsoon_rain_mm: "IMD monsoon rainfall climatology",
  imd_aridity_demartonne: "IMD aridity index",
  ingres_stage_of_extraction_pct: "IN-GRES groundwater extraction stage",
  ingres_stressed_units_pct: "IN-GRES stressed units share",
};

export function formatFeatureLabel(feature: string) {
  return featureLabels[feature] ?? feature.replaceAll("_", " ");
}
