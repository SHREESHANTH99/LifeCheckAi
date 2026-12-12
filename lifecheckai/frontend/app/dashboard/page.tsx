"use client";

import { motion } from "framer-motion";
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore, Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { useQueries } from "@tanstack/react-query";
import { getSafetyByCity } from "@/lib/api/safety";
import { safetyKeys } from "@/hooks/queries/queryKeys";
import { useSafetyData } from "@/app/hooks/useSafetyData";
import { SearchBar } from "@/components/ui/SearchBar";
import { Card } from "@/components/ui/Card";
import { LoadingPulse } from "@/components/ui/LoadingPulse";
import { DashboardSkeleton } from "@/components/dashboard/DashboardSkeleton";
import { SafetyHero } from "@/components/dashboard/SafetyHero";
import { MetricRail } from "@/components/dashboard/MetricRail";
import { MonitoredCityGrid, type MonitoredCitySnapshot, type MonitoredSortMode } from "@/components/dashboard/MonitoredCityGrid";
import { DashboardSearchBar } from "@/components/dashboard/DashboardSearchBar";
import {
  HealthProfileSelector,
  type HealthProfile,
  type ProfileConfig,
  PROFILES,
} from "@/components/profile/HealthProfileSelector";
import { PersonalRiskCard } from "@/components/profile/PersonalRiskCard";
import { calculatePersonalizedRisk } from "@/lib/profileRisk";
import { SafetyTimeline } from "@/components/forecast/SafetyTimeline";
import { VoiceBriefingButton } from "@/components/voice/VoiceBriefingButton";
import { VoiceSettingsPanel } from "@/components/voice/VoiceSettingsPanel";
import { useCityRealtime } from "@/hooks/useCityRealtime";
import { useProactiveVoiceAlerts } from "@/hooks/useProactiveVoiceAlerts";
import { Wind, AlertTriangle } from "lucide-react";
import { Dialog, DialogFooter, DialogClose } from "@/components/ui/Dialog";
import { INDIAN_STATE_NAMES } from "@/lib/indiaLocations";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";
const MONITORED_CITIES_KEY = "lifecheck_monitored_cities";
const QUICK_CITY_OPTIONS = INDIAN_STATE_NAMES;

interface LocationSuggestionResponse {
  suggestions?: Array<{
    city?: string;
    formatted_address?: string;
  }>;
}

function normalizeCityName(value: string): string {
  return value.trim().replace(/\s+/g, " ");
}

const monitoredEvent = "lifecheck:monitored-cities";

function subscribeMonitored(listener: () => void) {
  window.addEventListener(monitoredEvent, listener);
  window.addEventListener("storage", listener);
  return () => {
    window.removeEventListener(monitoredEvent, listener);
    window.removeEventListener("storage", listener);
  };
}

function readMonitored() {
  try {
    return localStorage.getItem(MONITORED_CITIES_KEY) ?? "[]";
  } catch {
    return "[]";
  }
}

function storeMonitored(cities: string[]) {
  try {
    localStorage.setItem(MONITORED_CITIES_KEY, JSON.stringify(cities));
    window.dispatchEvent(new Event(monitoredEvent));
  } catch {
    return;
  }
}

const containerVariants = {
  hidden: { opacity: 0 },
  visible: { opacity: 1, transition: { staggerChildren: 0.08 } },
};
const itemVariants = {
  hidden: { opacity: 0, y: 16 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.4 } },
};

function DashboardPageContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const clearCity = useCallback(() => router.push("/dashboard"), [router]);
  const { data, loading, error, city, search: selectCity, refresh, isLocating, locateMe } =
    useSafetyData(searchParams.get("city") ?? undefined, clearCity);
  const search = useCallback((input: string) => {
    const requested = normalizeCityName(input);
    if (!requested) return;
    selectCity(requested);
    router.push(`/dashboard?city=${encodeURIComponent(requested)}`);
  }, [router, selectCity]);
  const { watcherCount } = useCityRealtime(data?.city || city, data?.coordinates);
  const storedCities = useSyncExternalStore(subscribeMonitored, readMonitored, () => "[]");
  const monitoredCities = useMemo<string[]>(() => {
    try {
      const stored: unknown = JSON.parse(storedCities);
      return Array.isArray(stored)
        ? stored.filter((entry): entry is string => typeof entry === "string").map(normalizeCityName).filter(Boolean).slice(0, 8)
        : [];
    } catch {
      return [];
    }
  }, [storedCities]);
  const [selectedProfile, setSelectedProfile] = useState<HealthProfile>("general");
  const [profileConfig, setProfileConfig] = useState<ProfileConfig>(PROFILES[0]);
  const [sortMode, setSortMode] = useState<MonitoredSortMode>("risk");
  const [alertsDialogOpen, setAlertsDialogOpen] = useState(false);

  useProactiveVoiceAlerts(
    data?.city,
    data?.overall?.verdict,
    data?.air_quality?.aqi,
    data?.weather?.temp_celsius,
  );

  const monitoredQueries = useQueries({
    queries: monitoredCities.map((entry) => ({
      queryKey: safetyKeys.city(entry),
      queryFn: ({ signal }: { signal: AbortSignal }) => getSafetyByCity(entry, signal),
      staleTime: 60_000,
    })),
  });

  const addMonitoredCity = (inputCity: string) => {
    const normalized = normalizeCityName(inputCity);
    if (!normalized || monitoredCities.some((entry) => entry.toLowerCase() === normalized.toLowerCase())) return;
    storeMonitored([normalized, ...monitoredCities].slice(0, 8));
  };

  const removeMonitoredCity = (cityName: string) => {
    storeMonitored(monitoredCities.filter((entry) => entry !== cityName));
  };

  const monitoredEntries = monitoredCities.map<MonitoredCitySnapshot>((entry, index) => {
    const query = monitoredQueries[index];
    const snapshot = query?.data;
    return {
      city: entry,
      verdict: snapshot?.overall.verdict ?? "UNKNOWN",
      summary: snapshot?.overall.summary ?? (query?.isPending ? "Loading conditions…" : "Conditions unavailable."),
      aqi: snapshot?.air_quality.aqi ?? null,
      temp: snapshot?.weather.temp_celsius ?? null,
      humidity: snapshot?.weather.humidity_percent ?? null,
      pollenLevel: snapshot?.pollen?.level ?? "",
      source: snapshot?.source ?? "unavailable",
      updatedAt: query?.dataUpdatedAt ?? 0,
    };
  }).sort((a, b) => {
    if (sortMode === "name") return a.city.localeCompare(b.city);
    if (sortMode === "aqi") return (b.aqi ?? -1) - (a.aqi ?? -1);
    const riskRank = { UNSAFE: 0, CAUTION: 1, SAFE: 2, UNKNOWN: 3 };
    return riskRank[a.verdict] - riskRank[b.verdict];
  });

  const fetchLocationSuggestions = useCallback(async (query: string) => {
    if (query.trim().length < 2) return [];
    const response = await fetch(`${API_BASE}/api/location-suggestions?q=${encodeURIComponent(query)}&limit=8`);
    if (!response.ok) return [];
    const payload = (await response.json()) as LocationSuggestionResponse;
    return (payload.suggestions || [])
      .map((entry) => {
        const value = entry.city || entry.formatted_address || "";
        if (!value) return null;
        return { value, subtitle: entry.formatted_address && entry.formatted_address !== value ? entry.formatted_address : undefined };
      })
      .filter(Boolean) as Array<{ value: string; subtitle?: string }>;
  }, []);

  const smartQuickCities = useMemo(() => {
    const merged = [...monitoredCities, ...QUICK_CITY_OPTIONS];
    return merged.filter((c, i) => merged.findIndex((x) => x.toLowerCase() === c.toLowerCase()) === i);
  }, [monitoredCities]);

  useEffect(() => {
    const onLocate = () => locateMe();
    const onRefresh = () => refresh();
    window.addEventListener("lifecheck:locate-me", onLocate);
    window.addEventListener("lifecheck:refresh", onRefresh);
    return () => {
      window.removeEventListener("lifecheck:locate-me", onLocate);
      window.removeEventListener("lifecheck:refresh", onRefresh);
    };
  }, [locateMe, refresh]);

  useEffect(() => {
    if (!data) return;
    document.title = `${data.city} Safety Report — ${profileConfig.label} Profile`;
  }, [data, profileConfig.label]);

  const personalRisk = useMemo(() => (!data ? null : calculatePersonalizedRisk(data, profileConfig)), [data, profileConfig]);
  const alertCount = data?.alerts?.length ?? 0;

  // ── Error state ──────────────────────────────────────────────────────────
  if (error && !data) {
    return (
      <div className="min-h-screen px-4 sm:px-8 lg:px-16 py-8">
        <div className="max-w-2xl mx-auto mt-8">
          <SearchBar onSearch={search} onUseCurrentLocation={locateMe} placeholder="Search any city..." isLocating={isLocating} quickCities={smartQuickCities} fetchSuggestions={fetchLocationSuggestions} />
          <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} className="mt-8">
            <Card className="border-unsafe/30 text-center py-12">
              <AlertTriangle size={48} className="text-unsafe mx-auto mb-4" />
              <h1 className="h3-card mb-2">Conditions unavailable</h1>
              <p className="body-base mb-6">{error}</p>
              <button onClick={refresh} className="btn-primary">Try Again</button>
            </Card>
          </motion.div>
        </div>
      </div>
    );
  }

  // ── Empty state ──────────────────────────────────────────────────────────
  if (!data && !loading) {
    return (
      <div className="min-h-screen px-4 sm:px-8 lg:px-16 py-8">
        <div className="max-w-2xl mx-auto mt-8">
          <SearchBar onSearch={search} onUseCurrentLocation={locateMe} placeholder="Search for an Indian city" isLocating={isLocating} quickCities={smartQuickCities} fetchSuggestions={fetchLocationSuggestions} />
          <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} className="mt-8">
            <Card className="text-center py-16">
              <Wind size={48} className="text-text-muted mx-auto mb-4" />
              <h1 className="h3-card mb-2">Find city conditions</h1>
              <p className="body-base">Search for a city to see the available outdoor readings.</p>
            </Card>
          </motion.div>
        </div>
      </div>
    );
  }

  // ── Main dashboard ────────────────────────────────────────────────────────
  return (
    <div className="min-h-screen">
      <DashboardSearchBar
        data={data}
        loading={loading}
        isLocating={isLocating}
        watcherCount={watcherCount}
        quickCities={smartQuickCities}
        onSearch={search}
        onLocate={locateMe}
        onRefresh={refresh}
        fetchSuggestions={fetchLocationSuggestions}
      />

      {loading && <LoadingPulse inline text="Fetching safety data..." />}

      {data && (
        <motion.div
          variants={containerVariants}
          initial="hidden"
          animate="visible"
          className="max-w-7xl mx-auto px-4 sm:px-8 py-8 flex flex-col gap-6"
        >
          {/* Verdict hero */}
          <SafetyHero data={data} variants={itemVariants} />

          {/* AQI / Temp / Pollen / UV rail */}
          <MetricRail data={data} variants={itemVariants} />
          {error && <p role="status" className="text-sm text-warning">{error}</p>}

          <nav aria-label="More about this city" className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
            <Link className="text-accent-primary underline underline-offset-4" href={`/map?city=${encodeURIComponent(data.city)}`}>Hazard map</Link>
            <Link className="text-accent-primary underline underline-offset-4" href={`/alerts?city=${encodeURIComponent(data.city)}`}>Local alerts</Link>
            <Link className="text-accent-primary underline underline-offset-4" href={data.water?.state ? `/water?state=${encodeURIComponent(data.water.state)}` : "/water"}>Water records</Link>
            <Link className="text-accent-primary underline underline-offset-4" href={`/chat?city=${encodeURIComponent(data.city)}`}>Ask about conditions</Link>
          </nav>

          <SafetyTimeline currentData={data} />
          {Object.keys(data.air_quality.pollutants).length > 0 && (
            <details className="border-b border-border-default pb-4">
              <summary className="cursor-pointer font-medium">Pollutant readings</summary>
              <dl className="mt-3 grid grid-cols-2 gap-3 text-sm tabular-nums sm:grid-cols-4">
                {Object.entries(data.air_quality.pollutants).map(([name, reading]) => (
                  <div key={name}>
                    <dt className="text-text-secondary">{name.toUpperCase()}</dt>
                    <dd>{reading.value.toLocaleString("en-IN")} {reading.units}</dd>
                  </div>
                ))}
              </dl>
            </details>
          )}

          {/* Profile + Voice settings strip */}
          <motion.div variants={itemVariants} className="card !p-0 overflow-hidden mb-2">
            <div className="flex flex-col sm:flex-row divide-y sm:divide-y-0 sm:divide-x divide-border-default">
              <div className="flex-1 p-4 bg-bg-card">
                <HealthProfileSelector
                  onProfileChange={(profile, config) => { setSelectedProfile(profile); setProfileConfig(config); }}
                  embedded={true}
                />
              </div>
              <div className="flex-1 p-4 bg-bg-card">
                <VoiceSettingsPanel embedded={true} />
              </div>
            </div>
          </motion.div>

          {/* Personalized risk panel */}
          {selectedProfile !== "general" && personalRisk && (
            <motion.div variants={itemVariants}>
              <PersonalRiskCard
                risk={personalRisk}
                profile={profileConfig}
                onChangeProfile={() => window.dispatchEvent(new CustomEvent("lifecheck:open-profile"))}
              />
            </motion.div>
          )}

          {/* Monitored territories */}
          <MonitoredCityGrid
            entries={monitoredEntries}
            onSearch={search}
            onAdd={addMonitoredCity}
            onRemove={removeMonitoredCity}
            currentCity={data?.city}
            sortMode={sortMode}
            onSortChange={setSortMode}
            variants={itemVariants}
          />

          {/* Active alerts dialog — opened from voice alert or external event */}
          {data.alerts && data.alerts.length > 0 && (
            <Dialog
              open={alertsDialogOpen}
              onOpenChange={setAlertsDialogOpen}
              title={`Active Alerts — ${data.city}`}
              description={`${data.alerts.length} alert${data.alerts.length !== 1 ? "s" : ""} detected for your current location.`}
              trigger={<button type="button"
                className="self-start rounded-md border border-border-default px-3 py-2 text-sm text-text-secondary">
                View {alertCount} condition {alertCount === 1 ? "flag" : "flags"}
              </button>}
            >
              <ul className="flex flex-col gap-3 max-h-80 overflow-y-auto pr-1">
                {data.alerts.map((alert, i) => (
                  <li key={alert.id ?? i} className="flex items-start gap-3 p-3 rounded-xl bg-white/5 border border-white/8">
                    <span className={`shrink-0 mt-0.5 w-2 h-2 rounded-full ${
                      alert.severity === "critical" || alert.severity === "UNSAFE" ? "bg-danger" :
                      alert.severity === "high" || alert.severity === "CAUTION" ? "bg-warning" : "bg-safe"
                    }`} aria-hidden="true" />
                    <div>
                      {alert.title && <p className="text-sm font-semibold text-text-primary">{alert.title}</p>}
                      <p className="text-xs text-text-muted mt-0.5">{alert.message ?? alert.description ?? "No details."}</p>
                    </div>
                  </li>
                ))}
              </ul>
              <DialogFooter>
                <DialogClose asChild>
                  <button className="btn-primary text-sm">Dismiss</button>
                </DialogClose>
              </DialogFooter>
            </Dialog>
          )}
        </motion.div>
      )}
      <VoiceBriefingButton safetyData={data || null} />
    </div>
  );
}

export default function DashboardPage() {
  return (
    <Suspense fallback={<DashboardSkeleton />}>
      <DashboardPageContent />
    </Suspense>
  );
}
