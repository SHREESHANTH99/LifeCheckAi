import { apiClient } from "./client";
import { parseSafetyResponse, type SafetyDataValidated } from "./schemas/safety";

export interface LocationSuggestion {
  city?: string;
  formatted_address?: string;
  lat?: number;
  lon?: number;
  state?: string | null;
  district?: string | null;
  resolution_source?: string;
  postal_code?: string;
}

export interface LocationSuggestionResponse {
  query: string;
  count: number;
  suggestions: LocationSuggestion[];
}

export interface LiveCitiesResponse {
  count: number;
  cities: Array<{
    city: string;
    data: unknown;
    age_seconds: number;
  }>;
}

/**
 * Fetch complete safety snapshot for a city name, validated via Zod schema.
 */
export async function getSafetyByCity(city: string, signal?: AbortSignal): Promise<SafetyDataValidated> {
  const raw = await apiClient<unknown>("/api/check-safety", {
    params: { city },
    signal,
  });
  return parseSafetyResponse(raw);
}

/**
 * Fetch safety snapshot by GPS coordinates, validated via Zod schema.
 */
export async function getSafetyByCoordinates(
  lat: number,
  lon: number
): Promise<SafetyDataValidated> {
  const raw = await apiClient<unknown>("/api/check-safety-by-coordinates", {
    params: { lat, lon },
  });
  return parseSafetyResponse(raw);
}

/**
 * Fetch live snapshots for all monitored cities in backend scheduler cache.
 */
export async function getLiveCities(): Promise<LiveCitiesResponse> {
  return apiClient<LiveCitiesResponse>("/api/cities/live");
}

/**
 * Fetch location suggestions for autocompletion.
 */
export async function getLocationSuggestions(
  query: string,
  limit = 8,
  signal?: AbortSignal,
): Promise<LocationSuggestion[]> {
  const res = await apiClient<LocationSuggestionResponse>("/api/location-suggestions", {
    params: { q: query, limit },
    signal,
  });
  return res.suggestions || [];
}

export async function searchIndianLocations(query: string, signal?: AbortSignal) {
  const rows = await getLocationSuggestions(query, 8, signal);
  return rows.flatMap(row => {
    if (!row.city) return [];
    const value = row.postal_code ?? (row.resolution_source === "coordinate_input"
      ? row.formatted_address ?? row.city
      : [...new Set([row.city, row.state, row.district].filter(Boolean))].join(", "));
    return [{ value, subtitle: row.formatted_address, label: row.city }];
  });
}

export interface MapCityAir {
  city: string;
  coordinates?: { lat: number; lon: number };
  air: { aqi: number | null; source?: string | null; provenance?: string | null };
}

export function getMapCityAqi(signal?: AbortSignal) {
  return apiClient<{ cities: MapCityAir[] }>("/api/cities/aqi", { signal });
}
