"use client";

import { API_BASE } from "@/lib/api/client";
import { useEffect, useEffectEvent, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { useRouter } from "next/navigation";
import {
  Search,
  LayoutDashboard,
  Map,
  MessageSquare,
  Bell,
  Droplets,
  Mic,
  LocateFixed,
  RefreshCw,
  User,
  Shield,
  ArrowRight,
  Sun,
  Moon,
} from "lucide-react";
import { useCommandPalette } from "@/hooks/useCommandPalette";
import { useTheme } from "@/app/context/ThemeContext";
import { trackTaskStart, trackTaskComplete, trackInteraction } from "@/lib/telemetry";

const RECENT_KEY = "lifecheck_recent_searches";

type CityResult = { value: string; subtitle?: string };

type PaletteAction = {
  id: string;
  label: string;
  subtitle: string;
  icon: React.ReactNode;
  shortcut?: string;
  run: () => void;
};

interface CommandPaletteProps {
  onCitySelect: (city: string) => void;
  onVoiceBriefing: () => void;
  onLocateMe: () => void;
}

export function CommandPalette({
  onCitySelect,
  onVoiceBriefing,
  onLocateMe,
}: CommandPaletteProps) {
  const router = useRouter();
  const { isOpen, close } = useCommandPalette();
  const { theme, toggleTheme } = useTheme();
  const [query, setQuery] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [cityResults, setCityResults] = useState<CityResult[]>([]);
  const [loadingCities, setLoadingCities] = useState(false);

  const isMac = useMemo(
    () => typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform),
    [],
  );

  useEffect(() => {
    if (!isOpen) {
      setQuery("");
      setSelectedIndex(0);
    } else {
      trackTaskStart("find_safety");
      trackTaskStart("navigate_to_alerts");
    }
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen || query.trim().length < 2) {
      setCityResults([]);
      setLoadingCities(false);
      return;
    }

    let active = true;
    setLoadingCities(true);
    const timer = setTimeout(async () => {
      try {
        const res = await fetch(
          `${API_BASE}/api/location-suggestions?q=${encodeURIComponent(query)}&limit=8`,
        ).catch(() => null);
        if (!res?.ok || !active) {
          if (active) setCityResults([]);
          return;
        }
        const payload = await res.json();
        const suggestions = Array.isArray(payload?.suggestions) ? payload.suggestions : [];
        const mapped = suggestions
          .map((entry: { city?: string; formatted_address?: string }) => ({
            value: entry.city || entry.formatted_address || "",
            subtitle: entry.formatted_address,
          }))
          .filter((entry: CityResult) => !!entry.value)
          .slice(0, 8);
        setCityResults(mapped);
      } finally {
        if (active) setLoadingCities(false);
      }
    }, 220);

    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [isOpen, query]);

  const recent = useMemo(() => {
    if (!isOpen || typeof window === "undefined") return [] as string[];
    try {
      const raw = localStorage.getItem(RECENT_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed)
        ? parsed.filter((item) => typeof item === "string").slice(0, 5)
        : [];
    } catch {
      return [];
    }
  }, [isOpen]);

  const pages: PaletteAction[] = [
    {
      id: "page-dashboard",
      label: "Conditions",
      subtitle: "Current air quality, weather, and hourly forecast",
      icon: <LayoutDashboard size={16} className="text-accent-primary" />,
      run: () => router.push("/dashboard"),
    },
    {
      id: "page-water",
      label: "Water Quality",
      subtitle: "Pan-India borewell & domestic impact",
      icon: <Droplets size={16} className="text-accent-primary" />,
      run: () => router.push("/water"),
    },
    {
      id: "page-map",
      label: "Hazard Map",
      subtitle: "Live city AQI, fires, and community reports",
      icon: <Map size={16} className="text-accent-primary" />,
      run: () => router.push("/map"),
    },
    {
      id: "page-alerts",
      label: "Alerts",
      subtitle: "Official bulletins and local flags",
      icon: <Bell size={16} className="text-warning" />,
      run: () => router.push("/alerts"),
    },
    {
      id: "page-chat",
      label: "Assistant",
      subtitle: "Ask grounded environmental questions",
      icon: <MessageSquare size={16} className="text-accent-primary" />,
      run: () => router.push("/chat"),
    },
  ];

  const actions: PaletteAction[] = [
    {
      id: "action-voice",
      label: "Play Voice Briefing",
      subtitle: "Speak latest safety snapshot",
      icon: <Mic size={16} className="text-accent-primary" />,
      run: onVoiceBriefing,
      shortcut: isMac ? "⌘B" : "Ctrl+B",
    },
    {
      id: "action-locate",
      label: "Use My Location",
      subtitle: "Run geolocation safety check",
      icon: <LocateFixed size={16} className="text-safe" />,
      run: onLocateMe,
      shortcut: isMac ? "⌘L" : "Ctrl+L",
    },
    {
      id: "action-refresh",
      label: "Refresh Data",
      subtitle: "Refresh active page safety data",
      icon: <RefreshCw size={16} className="text-text-secondary" />,
      run: () => window.dispatchEvent(new CustomEvent("lifecheck:refresh")),
      shortcut: isMac ? "⌘R" : "Ctrl+R",
    },
    {
      id: "action-profile",
      label: "Change Health Profile",
      subtitle: "Adjust personal risk thresholds",
      icon: <User size={16} className="text-accent-primary" />,
      run: () => window.dispatchEvent(new CustomEvent("lifecheck:open-profile")),
    },
    {
      id: "action-theme",
      label: theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode",
      subtitle: theme === "dark" ? "Use crisp editorial light theme" : "Use pure black (#000000) dark theme",
      icon: theme === "dark" ? <Sun size={16} className="text-accent-primary" /> : <Moon size={16} className="text-accent-primary" />,
      run: toggleTheme,
    },
  ];

  const cityActions: PaletteAction[] = cityResults.map((entry, index) => ({
    id: `city-${entry.value}-${index}`,
    label: entry.value,
    subtitle: entry.subtitle || "Check conditions",
    icon: <ArrowRight size={16} className="text-accent-primary" />,
    run: () => {
      trackTaskComplete("find_safety", { method: "command_palette", city: entry.value });
      trackInteraction("navigate_to_alerts");
      onCitySelect(entry.value);
    },
  }));

  const recentActions: PaletteAction[] = recent.map((cityName, index) => ({
    id: `recent-${cityName}-${index}`,
    label: cityName,
    subtitle: "Recent search",
    icon: <ArrowRight size={16} className="text-text-secondary" />,
    run: () => onCitySelect(cityName),
  }));

  const trimmed = query.trim().toLowerCase();
  const filteredPages = trimmed
    ? pages.filter((item) => item.label.toLowerCase().includes(trimmed) || item.subtitle.toLowerCase().includes(trimmed))
    : pages;
  const filteredActions = trimmed
    ? actions.filter((item) => item.label.toLowerCase().includes(trimmed) || item.subtitle.toLowerCase().includes(trimmed))
    : actions;

  const allResults: PaletteAction[] = [
    ...(trimmed ? cityActions : []),
    ...filteredPages,
    ...filteredActions,
    ...(!trimmed ? recentActions : []),
  ];

  const handleKeyDown = useEffectEvent((event: KeyboardEvent) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setSelectedIndex((prev) => (prev + 1) % Math.max(allResults.length, 1));
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      setSelectedIndex((prev) => (prev === 0 ? Math.max(allResults.length - 1, 0) : prev - 1));
    }
    if (event.key === "Enter") {
      event.preventDefault();
      const target = allResults[selectedIndex];
      if (!target) return;
      target.run();
      close();
    }
    if (event.key === "Escape") {
      event.preventDefault();
      close();
    }
  });

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (event: KeyboardEvent) => handleKeyDown(event);
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen]);

  useEffect(() => {
    setSelectedIndex(0);
  }, [query]);

  return (
    <AnimatePresence>
      {isOpen && (
        <motion.div
          role="dialog"
          aria-modal="true"
          aria-label="Quick navigation and search"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-[100] bg-black/70 px-4 backdrop-blur-sm"
          onClick={close}
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.96, y: 12 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.96, y: 12 }}
            transition={{ duration: 0.14 }}
            onClick={(event) => event.stopPropagation()}
            className="mx-auto mt-[14vh] w-full max-w-xl overflow-hidden rounded-2xl border border-border-light bg-bg-card shadow-popover"
          >
            <div className="flex h-14 items-center gap-3 border-b border-border-default px-4">
              <Search size={17} className="text-text-muted" aria-hidden="true" />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search an Indian city, PIN code, or jump to a page…"
                aria-label="Quick search"
                className="flex-1 bg-transparent text-sm text-text-primary placeholder-text-muted outline-none"
                autoFocus
              />
              <kbd className="rounded border border-border-default bg-bg-secondary px-1.5 py-0.5 font-mono text-[10px] text-text-muted">
                ESC
              </kbd>
            </div>

            <div className="max-h-[380px] overflow-y-auto py-1">
              {loadingCities && query.trim().length >= 2 && (
                <div className="px-4 py-2.5 text-xs text-text-secondary">Searching locations…</div>
              )}
              {allResults.map((item, index) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    item.run();
                    close();
                  }}
                  className={`flex min-h-12 w-full cursor-pointer items-center gap-3 border-l-2 px-4 py-2 text-left transition-colors ${
                    index === selectedIndex
                      ? "border-l-accent-primary bg-accent-primary/10"
                      : "border-l-transparent hover:bg-bg-card-hover"
                  }`}
                >
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center" aria-hidden="true">
                    {item.icon}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium text-text-primary">{item.label}</span>
                    <span className="block truncate text-xs text-text-secondary">{item.subtitle}</span>
                  </span>
                  {item.shortcut && (
                    <kbd className="rounded border border-border-default bg-bg-secondary px-1.5 py-0.5 font-mono text-[10px] text-text-muted">
                      {item.shortcut}
                    </kbd>
                  )}
                </button>
              ))}
            </div>

            <div className="flex h-9 items-center justify-between border-t border-border-default bg-bg-secondary/50 px-4 text-xs text-text-muted">
              <div className="flex items-center gap-3">
                <span>↑↓ move</span>
                <span>↵ open</span>
                <span>esc close</span>
              </div>
              <div className="inline-flex items-center gap-1.5">
                <Shield size={12} aria-hidden="true" /> LifeCheck AI
              </div>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
