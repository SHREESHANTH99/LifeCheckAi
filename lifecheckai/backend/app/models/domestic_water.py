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
    uncertainty_method: Literal["split_cqr", "empirical_residual"] | None = None
    forecast_regime: Literal["monitored_residual", "spatial_rfsi", "persistence_fallback", "legacy_v2"] | None = None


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
    drinking_standard: Literal["BIS IS 10500:2012 (Amendments 1–4, reaffirmed 2023)"] = (
        "BIS IS 10500:2012 (Amendments 1–4, reaffirmed 2023)"
    )
    notes: list[str]
