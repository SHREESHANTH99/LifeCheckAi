import { apiClient } from "@/lib/api/client";
import { createBrowserUuid } from "@/lib/browser-uuid";

let fallbackSessionId: string | undefined;

export function getSessionId(): string {
  if (typeof window === "undefined") return "server";
  try {
    const existing = sessionStorage.getItem("lifecheck_session");
    if (existing) return existing;
    const id = createBrowserUuid();
    sessionStorage.setItem("lifecheck_session", id);
    return id;
  } catch {
    return fallbackSessionId ??= createBrowserUuid();
  }
}

export interface UserPresence {
  sessionId: string;
  city: string;
  lat: number | null;
  lon: number | null;
  timestamp: number;
  avatar: string;
}

export interface CrowdReport {
  id: string;
  sessionId: string;
  city: string;
  lat: number;
  lon: number;
  type: "smoke" | "flood" | "dust_storm" | "chemical" | "road_block" | "safe_zone";
  description: string;
  upvotes: number;
  timestamp: number;
}

export interface ActivityEvent {
  id: string;
  type: "city_check" | "crowd_report" | "alert_triggered";
  city: string;
  sessionId: string;
  avatar: string;
  message: string;
  timestamp: number;
}

export async function broadcastPresence({ city, sessionId, avatar }: Pick<UserPresence, "city" | "sessionId" | "avatar">): Promise<void> {
  await apiClient("/realtime/presence", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ city, sessionId, avatar }),
  }).catch(() => {});
}

export async function getActivePresence(): Promise<UserPresence[] | null> {
  return apiClient<UserPresence[]>("/realtime/presence").catch(() => null);
}

export async function submitCrowdReport(
  report: Omit<CrowdReport, "id" | "upvotes" | "timestamp">
): Promise<CrowdReport | null> {
  return apiClient<CrowdReport>("/realtime/crowd-report", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(report),
  }).catch(() => null);
}

export function voteForCrowdReport(id: string, sessionId: string) {
  return apiClient<CrowdReport>(`/realtime/crowd-report/${encodeURIComponent(id)}/upvote`, {
    method: "PUT", params: { sessionId },
  }).catch(() => null);
}

export async function getCrowdReports(
  lat?: number,
  lon?: number,
  radius?: number
): Promise<CrowdReport[]> {
  return apiClient<CrowdReport[]>("/realtime/crowd-reports", {
    params: { lat, lon, radius_km: radius },
  }).catch(() => []);
}

export async function getActivityFeed(limit = 20): Promise<ActivityEvent[]> {
  return apiClient<ActivityEvent[]>("/realtime/activity", { params: { limit } }).catch(() => []);
}

export const AVATARS = ["🛡️", "🌍", "🔬", "⚡", "🌿", "🔭", "🧬", "🌊"];

export function getAvatar(sessionId: string): string {
  return AVATARS[sessionId.charCodeAt(sessionId.length - 1) % AVATARS.length];
}
