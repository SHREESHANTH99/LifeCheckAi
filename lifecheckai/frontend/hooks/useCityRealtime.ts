"use client";

import { useEffect, useState } from "react";
import { broadcastPresence, getActivePresence, getAvatar, getCrowdReports, getSessionId } from "@/lib/realtime-api";

export function useCityRealtime(city?: string, coords?: { lat: number; lon: number } | null) {
  const normalizedCity = city?.trim().toLowerCase();
  const lat = coords?.lat;
  const lon = coords?.lon;
  const [state, setState] = useState({ city: "", watcherCount: null as number | null, sharedAlerts: [] as {
    id: string; city: string; severity: string; message: string; createdAt: number;
  }[] });

  useEffect(() => {
    if (!normalizedCity || !city) return;
    let active = true;
    const sessionId = getSessionId();
    async function refresh() {
      if (lat != null && lon != null && city && city !== "Selected coordinates") {
        await broadcastPresence({ sessionId, city, avatar: getAvatar(sessionId) });
      }
      const [watchers, reports] = await Promise.all([getActivePresence(), getCrowdReports()]);
      if (active && normalizedCity) {
        setState({
          city: normalizedCity,
          watcherCount: watchers?.filter(row => row.city.toLowerCase() === normalizedCity).length ?? null,
          sharedAlerts: reports.filter(row => row.city.toLowerCase() === normalizedCity).slice(0, 6).map(row => ({
            id: row.id, city: row.city, severity: row.type.replaceAll("_", " "),
            message: row.description || row.type.replaceAll("_", " "), createdAt: row.timestamp,
          })),
        });
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 15_000);
    return () => { active = false; window.clearInterval(timer); };
  }, [city, normalizedCity, lat, lon]);

  return state.city === normalizedCity ? state : { watcherCount: null, sharedAlerts: [] };
}
