export interface Coordinates {
  lat: number;
  lon: number;
}

export interface SafetyResult {
  level: string;
  safe: boolean | null;
  advice: string;
}

interface ReadingEvidence {
  source?: string | null;
  observed_at?: string | null;
  model_valid_at?: string | null;
  fetched_at?: string | null;
}

export interface AirQuality extends ReadingEvidence {
  provenance?: string | null;
  aqi: number;
  category: string;
  dominant_pollutant: string;
  pollutants: Record<string, { value: number; units: string }>;
  level: string;
  safe: boolean;
  advice: string;
  aqi_basis?: string | null;
  station_name?: string | null;
  station_distance_km?: number | null;
}

export interface Weather extends ReadingEvidence {
  temp_celsius: number;
  feels_like: number;
  humidity_percent: number;
  condition: string;
  uv_index: number;
  wind_speed: number;
  level: string;
  safe: boolean;
  advice: string;
}

export interface Pollen {
  types: Record<string, { level: number; category: string }>;
  level: string;
  advice: string;
  source?: string | null;
  missing_types?: string[];
}

export interface Overall {
  verdict: "SAFE" | "CAUTION" | "UNSAFE" | "UNKNOWN";
  color: "green" | "yellow" | "red";
  summary: string;
}

export interface SafetyData {
  city: string;
  formatted_address: string;
  coordinates: Coordinates;
  geocoding?: {
    provider?: string;
    match?: string;
    confidence?: number;
    place_id?: string;
    location_type?: string;
    source?: string;
  };
  overall: Overall;
  air_quality: AirQuality;
  weather: Weather;
  pollen: Pollen;
  water?: { state?: string | null } | null;
  source: string;
  cache_hit: boolean;
  data_incomplete?: boolean;
  realtime_sync?: string;
  composite_score?: number | null;
  outdoor_score?: number | null;
  water_baseline_score?: number | null;
  assembled_at?: string | null;
  missing_signals?: string[];
  alerts?: AlertItem[];
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: Date;
  error?: boolean;
}

export interface AlertItem {
  id?: string;
  city: string;
  type?: string;
  category?: "air" | "weather" | "pollen" | "uv" | "water";
  severity?: "SAFE" | "CAUTION" | "UNSAFE" | "critical" | "high" | "info" | "warning";
  level?: string;
  title?: string;
  message?: string;
  description?: string;
  timestamp?: Date | string;
}
