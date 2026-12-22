"use client";

import { motion } from "framer-motion";
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore, Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { useQueries } from "@tanstack/react-query";
import { getSafetyByCity, searchIndianLocations } from "@/lib/api/safety";
import { safetyKeys } from "@/hooks/queries/queryKeys";
import { useSafetyData } from "@/app/hooks/useSafetyData";
import { SearchBar } from "@/components/ui/SearchBar";
import { Card } from "@/components/ui/Card";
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
import { Wind, AlertTriangle, Map, Bell, Droplets, MessageSquare } from "lucide-react";
import { Dialog, DialogFooter, DialogClose } from "@/components/ui/Dialog";
import { INDIAN_STATE_NAMES } from "@/lib/indiaLocations";

const MONITORED_CITIES_KEY = "lifecheck_monitored_cities";
const QUICK_CITY_OPTIONS = INDIAN_STATE_NAMES;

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
  visible: { opacity: 1, transition: { staggerChildren: 0.06 } },
};
const itemVariants = {
  hidden: { opacity: 0, y: 12 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.3 } },
};

function DashboardPageContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const clearCity = useCallback(() => router.push("/dashboard"), [router]);
  const { data, loading, error, city, search: selectCity, refresh, isLocating, locateMe } =
    useSafetyData(searchParams.get("city") ?? undefined, clearCity);
  const search = useCallback(
    (input: string) => {
      const requested = normalizeCityName(input);
      if (!requested) return;
      selectCity(requested);
      router.push(`/dashboard?city=${encodeURIComponent(requested)}`);
    },
    [router, selectCity],
  );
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

  const monitoredEntries = monitoredCities
    .map<MonitoredCitySnapshot>((entry, index) => {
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
    })
    .sort((a, b) => {
      if (sortMode === "name") return a.city.localeCompare(b.city);
      if (sortMode === "aqi") return (b.aqi ?? -1) - (a.aqi ?? -1);
      const riskRank = { UNSAFE: 0, CAUTION: 1, SAFE: 2, UNKNOWN: 3 };
      return riskRank[a.verdict] - riskRank[b.verdict];
    });

  const fetchLocationSuggestions = searchIndianLocations;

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
    document.title = `${data.city} Conditions — LifeCheck AI`;
  }, [data]);

  const personalRisk = useMemo(() => (!data ? null : calculatePersonalizedRisk(data, profileConfig)), [data, profileConfig]);
  const alertCount = data?.alerts?.length ?? 0;

  if (error && !data) {
    return (
      <div className="min-h-screen px-4 py-8 sm:px-8">
        <div className="mx-auto mt-6 max-w-2xl">
          <SearchBar
            onSearch={search}
            onUseCurrentLocation={locateMe}
            placeholder="Search a city, PIN code, or coordinates"
            isLocating={isLocating}
            quickCities={smartQuickCities}
            fetchSuggestions={fetchLocationSuggestions}
          />
          <motion.div initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} className="mt-6">
            <Card className="border-danger/35 py-10 text-center">
              <AlertTriangle size={36} className="mx-auto mb-3 text-danger" aria-hidden="true" />
              <h1 className="h3-card mb-2">Conditions unavailable</h1>
              <p className="body-base mb-6">{error}</p>
              <button type="button" onClick={refresh} className="btn-primary">
                Try again
              </button>
            </Card>
          </motion.div>
        </div>
      </div>
    );
  }

  if (loading && !data) {
    return <DashboardSkeleton />;
  }

  if (!data) {
    return (
      <div className="min-h-screen px-4 py-8 sm:px-8">
        <div className="mx-auto mt-6 max-w-2xl">
          <SearchBar
            onSearch={search}
            onUseCurrentLocation={locateMe}
            placeholder="Search for an Indian city, PIN code, or coordinates"
            isLocating={isLocating}
            quickCities={smartQuickCities}
            fetchSuggestions={fetchLocationSuggestions}
          />
          <motion.div initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} className="mt-6">
            <Card className="py-14 text-center">
              <Wind size={36} className="mx-auto mb-3 text-text-muted" aria-hidden="true" />
              <h1 className="h3-card mb-2">Find city conditions</h1>
              <p className="body-base">Search for any Indian city or PIN code to review current air and weather conditions.</p>
            </Card>
          </motion.div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen pb-24">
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

      <motion.div
        variants={containerVariants}
        initial="hidden"
        animate="visible"
        className="mx-auto flex max-w-7xl flex-col gap-6 px-4 py-6 sm:px-8 sm:py-8"
      >
        <SafetyHero data={data} variants={itemVariants} />

        <MetricRail data={data} variants={itemVariants} />

        {error && (
          <p role="status" className="rounded-lg border border-warning/30 bg-warning/10 px-4 py-2.5 text-sm text-warning">
            {error}
          </p>
        )}

        <nav aria-label="More about this city" className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
          <Link
            className="flex items-center gap-2.5 rounded-xl border border-border-default bg-bg-card px-4 py-3 text-sm font-medium text-text-primary transition-colors hover:border-accent-primary/50 hover:bg-bg-card-hover"
            href={`/map?city=${encodeURIComponent(data.city)}`}
          >
            <Map size={16} className="shrink-0 text-accent-primary" aria-hidden="true" />
            <span>Hazard map</span>
          </Link>
          <Link
            className="flex items-center gap-2.5 rounded-xl border border-border-default bg-bg-card px-4 py-3 text-sm font-medium text-text-primary transition-colors hover:border-accent-primary/50 hover:bg-bg-card-hover"
            href={`/alerts?city=${encodeURIComponent(data.city)}`}
          >
            <Bell size={16} className="shrink-0 text-accent-primary" aria-hidden="true" />
            <span>Local alerts</span>
          </Link>
          <Link
            className="flex items-center gap-2.5 rounded-xl border border-border-default bg-bg-card px-4 py-3 text-sm font-medium text-text-primary transition-colors hover:border-accent-primary/50 hover:bg-bg-card-hover"
            href={data.water?.state ? `/water?city=${encodeURIComponent(data.city)}&state=${encodeURIComponent(data.water.state)}` : `/water?city=${encodeURIComponent(data.city)}`}
          >
            <Droplets size={16} className="shrink-0 text-accent-primary" aria-hidden="true" />
            <span>Water records</span>
          </Link>
          <Link
            className="flex items-center gap-2.5 rounded-xl border border-border-default bg-bg-card px-4 py-3 text-sm font-medium text-text-primary transition-colors hover:border-accent-primary/50 hover:bg-bg-card-hover"
            href={`/chat?city=${encodeURIComponent(data.city)}`}
          >
            <MessageSquare size={16} className="shrink-0 text-accent-primary" aria-hidden="true" />
            <span>Ask about conditions</span>
          </Link>
        </nav>

        <SafetyTimeline currentData={data} />

        {Object.keys(data.air_quality.pollutants).length > 0 && (
          <details className="rounded-card border border-border-default bg-bg-card p-5 shadow-card" open>
            <summary className="cursor-pointer text-sm font-semibold text-text-primary">
              Pollutant breakdown ({Object.keys(data.air_quality.pollutants).length} parameters vs. CPCB 24h/8h reference)
            </summary>
            <dl className="mt-4 grid grid-cols-1 gap-3 text-sm tabular-nums sm:grid-cols-2 lg:grid-cols-4">
              {Object.entries(data.air_quality.pollutants).map(([name, reading]) => {
                const key = name.toLowerCase().replace(/[^a-z0-9]/g, "");
                const limit =
                  key === "pm25" ? 60
                  : key === "pm10" ? 100
                  : key === "no2" || key === "nitrogendioxide" ? 80
                  : key === "so2" || key === "sulphurdioxide" ? 80
                  : key === "o3" || key === "ozone" ? 100
                  : key === "co" || key === "carbonmonoxide" ? 2000
                  : null;
                const ratio = limit && reading.value != null ? reading.value / limit : null;
                const barWidth = ratio == null ? 0 : Math.min(100, Math.max(4, Math.round(ratio * 50)));
                const barTone =
                  ratio == null ? "bg-accent-primary"
                  : ratio <= 1 ? "bg-safe"
                  : ratio <= 2 ? "bg-warning"
                  : "bg-danger";
                return (
                  <div key={name} className="rounded-lg border border-border-default bg-bg-secondary/50 p-3">
                    <div className="flex items-baseline justify-between gap-2">
                      <dt className="text-xs font-medium uppercase tracking-wider text-text-secondary">{name}</dt>
                      {limit != null && (
                        <span className="font-mono text-[10px] text-text-muted">Ref ≤{limit}</span>
                      )}
                    </div>
                    <dd className="mt-1 font-mono text-base font-semibold text-text-primary">
                      {reading.value.toLocaleString("en-IN", { maximumFractionDigits: 1 })}{" "}
                      <span className="text-xs font-normal text-text-muted">{reading.units}</span>
                    </dd>
                    {limit != null && (
                      <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-bg-primary" aria-hidden="true">
                        <div className={`h-full rounded-full ${barTone}`} style={{ width: `${barWidth}%` }} />
                      </div>
                    )}
                  </div>
                );
              })}
            </dl>
          </details>
        )}

        <motion.div variants={itemVariants} className="overflow-hidden rounded-card border border-border-default bg-bg-card shadow-card">
          <div className="flex flex-col divide-y divide-border-default lg:flex-row lg:divide-x lg:divide-y-0">
            <div className="flex-1 p-5">
              <HealthProfileSelector
                onProfileChange={(profile, config) => {
                  setSelectedProfile(profile);
                  setProfileConfig(config);
                }}
                embedded
              />
            </div>
            <div className="flex-1 p-5">
              <VoiceSettingsPanel embedded />
            </div>
          </div>
        </motion.div>

        {selectedProfile !== "general" && personalRisk && (
          <motion.div variants={itemVariants}>
            <PersonalRiskCard
              risk={personalRisk}
              profile={profileConfig}
              onChangeProfile={() => window.dispatchEvent(new CustomEvent("lifecheck:open-profile"))}
            />
          </motion.div>
        )}

        <MonitoredCityGrid
          entries={monitoredEntries}
          onSearch={search}
          onAdd={addMonitoredCity}
          onRemove={removeMonitoredCity}
          currentCity={data.city}
          sortMode={sortMode}
          onSortChange={setSortMode}
          variants={itemVariants}
        />

        {data.alerts && data.alerts.length > 0 && (
          <Dialog
            open={alertsDialogOpen}
            onOpenChange={setAlertsDialogOpen}
            title={`Active condition flags — ${data.city}`}
            description={`${data.alerts.length} flag${data.alerts.length !== 1 ? "s" : ""} detected for your current location.`}
            trigger={
              <button
                type="button"
                className="self-start rounded-lg border border-border-default bg-bg-card px-4 py-2 text-sm font-medium text-text-primary transition-colors hover:border-border-light hover:bg-bg-card-hover"
              >
                View {alertCount} condition {alertCount === 1 ? "flag" : "flags"}
              </button>
            }
          >
            <ul className="flex max-h-80 flex-col gap-3 overflow-y-auto pr-1">
              {data.alerts.map((alert, i) => (
                <li key={alert.id ?? i} className="flex items-start gap-3 rounded-xl border border-border-default bg-bg-secondary/60 p-3">
                  <span
                    className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                      alert.severity === "critical" || alert.severity === "UNSAFE"
                        ? "bg-danger"
                        : alert.severity === "high" || alert.severity === "CAUTION"
                        ? "bg-warning"
                        : "bg-safe"
                    }`}
                    aria-hidden="true"
                  />
                  <div>
                    {alert.title && <p className="text-sm font-semibold text-text-primary">{alert.title}</p>}
                    <p className="mt-0.5 text-xs leading-relaxed text-text-secondary">
                      {alert.message ?? alert.description ?? "No details."}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
            <DialogFooter>
              <DialogClose asChild>
                <button type="button" className="btn-primary text-sm">
                  Dismiss
                </button>
              </DialogClose>
            </DialogFooter>
          </Dialog>
        )}
      </motion.div>

      <VoiceBriefingButton safetyData={data} />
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
