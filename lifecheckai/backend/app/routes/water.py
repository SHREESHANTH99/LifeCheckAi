from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..models.domestic_water import DomesticWaterImpactResponse
from ..services import ml_service
from ..services.domestic_water_service import DomesticWaterUnavailable, get_domestic_impact
from ..services.gemini_service import analyze_water_quality
from ..services.maps_service import LocationLookupUnavailable, coordinates_in_scope, get_coordinates
from ..services.water_service import (
    get_dataset_years,
    get_state_catalog,
    get_station_options,
    resolve_state_name,
)

router = APIRouter(prefix="/api/water", tags=["water"])


@router.get("/domestic-impact", response_model=DomesticWaterImpactResponse)
def domestic_impact(
    lat: float | None = Query(None, ge=6, le=38),
    lon: float | None = Query(None, ge=68, le=98),
    city: str | None = Query(None, min_length=1, max_length=120),
) -> DomesticWaterImpactResponse:
    if city is not None:
        if lat is not None or lon is not None:
            raise HTTPException(422, "Provide either a city or a latitude and longitude.")
        try:
            place = get_coordinates(city)
        except LocationLookupUnavailable as error:
            raise HTTPException(503, "City lookup is unavailable. Try coordinates.") from error
        if place is None or not coordinates_in_scope(place["lat"], place["lon"]):
            raise HTTPException(404, "No matching city in India.")
        lat, lon, city = place["lat"], place["lon"], place["city"]
    if lat is None or lon is None:
        raise HTTPException(422, "Provide both latitude and longitude or a city.")
    try:
        return get_domestic_impact(lat, lon, city)
    except DomesticWaterUnavailable as error:
        raise HTTPException(503, str(error)) from error


@router.get("/states")
def list_states():
    return {
        "states": get_state_catalog(),
        "dataset_years": get_dataset_years(),
        "count": len(get_state_catalog()),
    }


@router.get("/stations")
def get_stations(
    state: str = Query(..., description="Indian state to get monitoring locations for"),
    q: str | None = Query(None, description="Optional client-side search filter"),
):
    resolved_state = resolve_state_name(state)
    if not resolved_state:
        raise HTTPException(status_code=404, detail=f"State '{state}' was not found in the water dataset.")

    stations = get_station_options(resolved_state)
    if q:
        query = q.strip().lower()
        stations = [station for station in stations if query in station["name"].lower()]

    return {
        "state": resolved_state,
        "stations": stations,
        "count": len(stations),
    }


@router.get("/predict")
def predict_water_quality(
    state: str = Query(..., description="Indian state to predict water quality for"),
    station_id: str | None = Query(None, description="Optional monitoring location identifier"),
    location: str | None = Query(None, description="Optional free-text monitoring location name"),
):
    result = ml_service.predict_for_state(state, location=location, station_id=station_id)
    if not result or (station_id and result.get("scope") == "state"):
        raise HTTPException(
            status_code=404,
            detail=f"No water quality data was found for '{state}'.",
        )
    return result


@router.get("/trends")
def get_water_trends(
    state: str = Query(..., description="Indian state to get historical water trends for"),
    station_id: str | None = Query(None, description="Optional monitoring location identifier"),
    location: str | None = Query(None, description="Optional free-text monitoring location name"),
):
    result = ml_service.get_trends(state, location=location, station_id=station_id)
    if not result or (station_id and result.get("scope") == "state"):
        raise HTTPException(
            status_code=404,
            detail=f"No trends data was found for '{state}'.",
        )
    return result


@router.get("/nearby")
def get_nearby_water_quality(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
):
    result = ml_service.get_nearby_insights(lat, lon)
    if not result:
        raise HTTPException(
            status_code=404,
            detail="Unable to resolve a nearby monitoring location from the supplied coordinates.",
        )
    return result


@router.get("/model-metrics")
def model_metrics():
    return ml_service.get_metrics()


@router.get("/analyze")
def analyze(
    state: str = Query(..., description="State name"),
    station_id: str | None = Query(None, description="Optional monitoring location identifier"),
    location: str | None = Query(None, description="Optional free-text monitoring location name"),
):
    resolved = resolve_state_name(state)
    if not resolved:
        raise HTTPException(status_code=404, detail=f"State '{state}' was not found in the water dataset.")

    prediction = ml_service.predict_for_state(resolved, location=location, station_id=station_id)
    if not prediction:
        raise HTTPException(status_code=404, detail=f"No water data was found for '{resolved}'.")

    analysis = analyze_water_quality(
        state=resolved,
        params=prediction["parameters"],
        violations=prediction["violations"],
    )

    return {
        "state": resolved,
        "matched_location": prediction.get("matched_location"),
        "prediction": prediction["prediction"],
        "analysis": analysis,
    }
