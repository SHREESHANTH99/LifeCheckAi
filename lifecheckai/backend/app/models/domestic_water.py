from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Parameter = Literal[
    "ph", "tds", "hardness", "chloride", "sulphate", "alkalinity", "iron",
    "arsenic", "uranium_raw_ug_l", "magnesium", "nitrate", "fluoride",
    "e_coli", "total_coliform",
]
Unit = Literal["pH", "mg/L", "mg/L as CaCO3", "µg/L", "MPN/100 mL"]
ForecastMethod = Literal[
    "lightgbm_1yr", "persistence_fallback", "insufficient_local_history", "unavailable",
]
AssessmentStatus = Literal[
    "meets_tested_limits", "permissible_only", "exceeds_limits", "insufficient_data",
    "low", "moderate", "high",
]


class ResponseModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class StationProvenance(ResponseModel):
    station_key: str
    station_name: str
    district: str
    state: str
    latitude: float
    longitude: float
    sample_date: date
    distance_km: float
    source_type: Literal["groundwater"] = "groundwater"
    dataset: Literal["CGWB"] = "CGWB"
    aquifer_pas_name: str | None
    aquifer_mas_name: str | None
    latest_gwl_m: float | None
    gwl_depletion_slope_m_per_yr: float | None
    rainfall_departure_pct: float | None


class HydrogeologyContext(ResponseModel):
    aquifer_pas_code: str | None
    aquifer_pas_name: str | None
    aquifer_mas_name: str | None
    latest_gwl_m: float | None
    gwl_depletion_slope_m_per_yr: float | None
    rainfall_departure_pct: float | None
    rainfall_as_of: date | None
    rainfall_use: Literal["seasonal_context_only"] = "seasonal_context_only"


class ParameterReading(ResponseModel):
    value: float | None
    unit: Unit
    basis: Literal["local_idw", "nearest_station", "unavailable"]
    stations_used: int = Field(ge=0, le=5)
    source_station_count: int = Field(ge=0, le=5)
    source_station_distances_km: list[float]
    unit_note: str | None = None


class ShapDriver(ResponseModel):
    feature: str
    impact: float
    direction: Literal["increases_estimate", "decreases_estimate"]
    scale: Literal["log1p"] = "log1p"


class ParameterForecast(ResponseModel):
    forecast_method: ForecastMethod
    forecast_note: str
    forecast_year: int
    value: float | None
    unit: Unit
    p10: float | None = None
    p90: float | None = None
    shap_drivers: list[ShapDriver] = Field(default_factory=list)
    uncertainty_method: Literal["split_cqr", "empirical_residual", "mondrian_conformal"] | None = None
    forecast_regime: Literal["monitored_residual", "spatial_rfsi", "persistence_fallback", "legacy_v2", "geophysical_v4"] | None = None


class ExceedanceProbability(ResponseModel):
    probability: float = Field(ge=0, le=1)
    threshold_mg_l: float = Field(gt=0)
    label: str
    evidence_mode: Literal["local_station", "nearby_station"]


class UseCaseAssessment(ResponseModel):
    status: AssessmentStatus
    hardness_band: Literal["Soft", "Moderately Hard", "Hard", "Very Hard", "Severely Hard"] | None = None
    effects: list[str] = Field(default_factory=list)
    breached_params: list[Parameter] = Field(default_factory=list)
    borderline_params: list[Parameter] = Field(default_factory=list)
    untested_critical_params: list[str] = Field(default_factory=list)


class UseCaseAssessments(ResponseModel):
    drinking: UseCaseAssessment
    bathing: UseCaseAssessment
    laundry: UseCaseAssessment
    appliances: UseCaseAssessment


class TreatmentRecommendation(ResponseModel):
    priority: int
    treatment: Literal[
        "Whole-House Water Softener", "Inline Shower/Tap Hardness Filter",
        "Iron Removal Filter", "RO Purifier", "UV + UF Purifier",
    ]
    reason: str
    note: str | None = None


class SurfaceRiverContext(ResponseModel):
    source_type: Literal["surface_river"] = "surface_river"
    dataset: Literal["CPCB"] = "CPCB"
    sample_year: Literal[2024] = 2024
    station_name: str
    station_code: str
    distance_km: float
    dissolved_oxygen_min_mg_l: float | None
    dissolved_oxygen_max_mg_l: float | None
    bod_min_mg_l: float | None
    bod_max_mg_l: float | None
    fecal_coliform_min_mpn_per_100_ml: float | None
    fecal_coliform_max_mpn_per_100_ml: float | None


class CgwbHotspotSummary(ResponseModel):
    parameter: Literal["nitrate", "fluoride", "arsenic_ug_l", "uranium_ug_l", "iron", "manganese", "lead", "ec"]
    bis_threshold: float
    unit: str
    wells_within_25km: int = Field(ge=1)
    nearest_distance_km: float = Field(ge=0)
    nearest_location: str
    nearest_district: str
    nearest_value: float
    max_value_within_25km: float
    sample_season: Literal["Pre-Monsoon 2024"] = "Pre-Monsoon 2024"
    source_report: Literal["CGWB Annual Ground Water Quality Report 2025 (Annexures)"] = (
        "CGWB Annual Ground Water Quality Report 2025 (Annexures)"
    )


class RegionalScreeningRisk(ResponseModel):
    parameter: Literal["nitrate", "fluoride", "uranium_ug_l", "arsenic_ug_l"]
    label: str
    threshold: float
    unit: str
    screening_probability: float = Field(ge=0, le=1)
    risk_band: Literal["low", "moderate", "elevated"]
    district_cv_roc_auc: float
    top_drivers: list[str] = Field(default_factory=list)
    method_note: str = (
        "Spatial hydrogeological screening (SoilGrids, WorldClim, Coastline, IMD rainfall, NAQUIM aquifer, IN-GRES) "
        "calibrated against CGWB 2025 hotspots; confirms regional risk prior only, not a household tap test."
    )


class IngresExtractionContext(ResponseModel):
    assessment_year: int = 2025
    state: str
    district: str
    match_level: Literal["district", "state_median"]
    stage_of_extraction_pct: float | None
    extraction_category: Literal["Safe", "Semi-Critical", "Critical", "Over-Exploited", "Saline", "Unknown"]
    stressed_units_pct: float | None = None
    over_exploited_units: int | None = None
    critical_units: int | None = None
    safe_units: int | None = None
    total_assessment_units: int | None = None
    source: str = "CGWB National Compilation on Dynamic Ground Water Resources of India, 2025 (IN-GRES)"


class JjmRuralSupplyContext(ResponseModel):
    state: str
    financial_year: str
    lab_samples_tested: int = Field(ge=0)
    ftk_samples_tested: int = Field(ge=0)
    samples_contaminated: int = Field(ge=0)
    remedial_actions_taken: int = Field(ge=0)
    contamination_rate_pct: float | None = None
    remedial_coverage_pct: float | None = None
    up_ecoli_contamination_rate_pct: float | None = None
    up_total_coliform_contamination_rate_pct: float | None = None
    source: str = "JJM WQMIS Parliamentary Annex (Q1859 & Q6317)"
    scope_note: str = "State-level rural public drinking-water lab summary; does not replace a household microbial test."


class MineralHistoryPoint(ResponseModel):
    year: int
    sample_count: int = Field(ge=0)
    tds: float | None = None
    hardness: float | None = None
    chloride: float | None = None
    sulphate: float | None = None
    alkalinity: float | None = None
    iron: float | None = None
    ph: float | None = None


class MineralHistoryContext(ResponseModel):
    scope_label: str
    match_level: Literal["district", "state"]
    aggregation: Literal["median"] = "median"
    years: list[int]
    points: list[MineralHistoryPoint]


class DomesticWaterImpactResponse(ResponseModel):
    latitude: float
    longitude: float
    city: str | None
    resolved_place: str | None
    resolution_source: Literal["google", "open_meteo", "cgwb_gazetteer", "offline_capital", "coordinate_input", "india_post"]
    nearest_station_km: float
    coverage_mode: Literal["local_station", "nearby_station", "nearest_regional_fallback"]
    coverage_advisory: str | None
    spatial_confidence: Literal["low", "medium", "high"]
    sample_age_days: int | None = Field(default=None, ge=0)
    station: StationProvenance
    hydrogeology: HydrogeologyContext
    readings: dict[Parameter, ParameterReading]
    forecasts: dict[Parameter, ParameterForecast]
    exceedance_probabilities: dict[
        Literal["hardness_gt_200", "tds_gt_500", "chloride_gt_250", "iron_gt_0_3"], ExceedanceProbability,
    ] = Field(default_factory=dict)
    current_conditions: UseCaseAssessments
    future_outlook: UseCaseAssessments
    recommended_treatment: list[TreatmentRecommendation]
    nearby_surface_river: SurfaceRiverContext | None
    cgwb_2025_hotspots: list[CgwbHotspotSummary] = Field(default_factory=list)
    regional_screening_risks: dict[str, RegionalScreeningRisk] = Field(default_factory=dict)
    ingres_extraction_context: IngresExtractionContext | None = None
    jjm_rural_supply_context: JjmRuralSupplyContext | None = None
    mineral_history: MineralHistoryContext | None = None
    drinking_standard: Literal["BIS IS 10500:2012 (Amendments 1–4, reaffirmed 2023)"] = (
        "BIS IS 10500:2012 (Amendments 1–4, reaffirmed 2023)"
    )
    notes: list[str]
