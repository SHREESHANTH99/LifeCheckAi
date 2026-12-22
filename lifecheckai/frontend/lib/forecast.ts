import { z } from "zod";
import { apiClient } from "@/lib/api/client";

const verdict = z.enum(["SAFE", "CAUTION", "UNSAFE"]);
const ForecastSchema = z.object({
  timezone: z.string(),
  fetched_at: z.string().nullish(),
  bias_corrected: z.boolean().optional(),
  correction_scope: z.enum(["local_station", "pan_india"]).nullable().optional(),
  bias_model_version: z.string().nullable().optional(),
  model_mae_improvement_pct: z.number().nullable().optional(),
  hours: z.array(z.object({
    time: z.string(), aqi: z.number().nullable(), temperature: z.number().nullable(),
    verdict, advice: z.string(), bias_corrected: z.boolean().optional(),
  })).min(1),
  safe_activity_window: z.object({ start: z.string(), end: z.string(), verdict }).nullish(),
});

export async function fetchForecast(lat: number, lon: number, signal?: AbortSignal) {
  return ForecastSchema.parse(await apiClient<unknown>("/api/forecast", { params: { lat, lon }, signal }));
}

export function formatForecastTime(time: string, timezone: string, includeDate = false) {
  const hasOffset = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(time);
  const date = new Date(hasOffset ? time : `${time}Z`);
  if (!Number.isFinite(date.getTime())) return "Time unavailable";
  const format: Intl.DateTimeFormatOptions = {
    ...(includeDate ? { day: "numeric", month: "short" } : {}),
    hour: "numeric", minute: "2-digit",
    timeZone: hasOffset ? timezone : "UTC",
  };
  try {
    return new Intl.DateTimeFormat("en-IN", format).format(date);
  } catch {
    return new Intl.DateTimeFormat("en-IN", { ...format, timeZone: "UTC" }).format(date);
  }
}
