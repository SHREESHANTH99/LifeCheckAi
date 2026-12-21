"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import {
  type UserPresence,
  type CrowdReport,
  type ActivityEvent,
  broadcastPresence,
  getActivePresence,
  getCrowdReports,
  getActivityFeed,
  submitCrowdReport,
  voteForCrowdReport,
  getSessionId,
  getAvatar,
} from "@/lib/realtime-api";

interface UseRealtimeOptions {
  city?: string;
  lat?: number;
  lon?: number;
  enabled?: boolean;
  includeActivity?: boolean;
}

export function useRealtime({ city, lat, lon, enabled = true, includeActivity = true }: UseRealtimeOptions) {
  const [presence, setPresence] = useState<UserPresence[]>([]);
  const [crowdReports, setCrowdReports] = useState<CrowdReport[]>([]);
  const [activityFeed, setActivityFeed] = useState<ActivityEvent[]>([]);
  const [activeUserCount, setActiveUserCount] = useState<number | null>(null);
  const sessionId = getSessionId();
  const presenceInterval = useRef<ReturnType<typeof setInterval> | null>(null);
  const feedInterval = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (!enabled || !city || city === "Selected coordinates") return;

    const broadcast = async () => {
      await broadcastPresence({
        sessionId,
        city,
        avatar: getAvatar(sessionId),
      });
    };

    broadcast();
    presenceInterval.current = setInterval(() => { if (!document.hidden) void broadcast(); }, 20000);
    return () => {
      if (presenceInterval.current) clearInterval(presenceInterval.current);
    };
  }, [city, enabled, sessionId]);

  useEffect(() => {
    if (!enabled) return;

    let active = true;
    const fetchPresence = async () => {
      const data = await getActivePresence();
      if (!active) return;
      const fresh = (data ?? []).filter(
        (p) => p.sessionId !== sessionId && Date.now() - p.timestamp < 30000
      );
      setPresence(fresh);
      setActiveUserCount(data?.length ?? null);
    };

    fetchPresence();
    const interval = setInterval(() => { if (!document.hidden) void fetchPresence(); }, 18000);
    return () => { active = false; clearInterval(interval); };
  }, [enabled, sessionId]);

  useEffect(() => {
    if (!enabled || typeof lat !== "number" || typeof lon !== "number") return;

    let active = true;
    const fetchReports = async () => {
      const data = await getCrowdReports(lat, lon, 50);
      if (active) setCrowdReports(data);
    };

    fetchReports();
    const interval = setInterval(() => { if (!document.hidden) void fetchReports(); }, 30000);
    return () => { active = false; clearInterval(interval); };
  }, [lat, lon, enabled]);

  useEffect(() => {
    if (!enabled || !includeActivity) return;

    const fetchActivity = async () => {
      const data = await getActivityFeed(15);
      setActivityFeed(data);
    };

    fetchActivity();
    feedInterval.current = setInterval(() => { if (!document.hidden) void fetchActivity(); }, 30000);
    return () => {
      if (feedInterval.current) clearInterval(feedInterval.current);
    };
  }, [enabled, includeActivity]);

  const voteOnReport = useCallback(async (id: string) => {
    const updated = await voteForCrowdReport(id, sessionId);
    if (updated) setCrowdReports(reports => reports.map(report => report.id === id ? updated : report));
    return updated;
  }, [sessionId]);

  const addCrowdReport = useCallback(
    async (report: Omit<CrowdReport, "id" | "upvotes" | "timestamp" | "sessionId">) => {
      const result = await submitCrowdReport({ ...report, sessionId });
      if (result) {
        setCrowdReports((prev) => [result, ...prev.filter((item) => item.id !== result.id)]);
      }
      return result;
    },
    [sessionId]
  );

  return {
    presence,
    crowdReports,
    activityFeed,
    activeUserCount,
    sessionId,
    addCrowdReport,
    voteOnReport,
  };
}
