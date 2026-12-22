"use client";

import { useState, useCallback, useMemo, useRef, useEffect, useId } from "react";
import { MapPin, Navigation, Search, Loader2, Clock3, Compass, X } from "lucide-react";
import { trackTaskStart, trackTaskComplete } from "@/lib/telemetry";

const RECENT_SEARCHES_KEY = "lifecheck_recent_searches";
const MAX_RECENT = 6;
const DEFAULT_POPULAR_CITIES = [
  "Mumbai",
  "Delhi",
  "Bengaluru",
  "Chennai",
  "Hyderabad",
  "Kolkata",
  "Pune",
  "Ahmedabad",
];

interface SearchBarProps {
  onSearch: (city: string) => void;
  onUseCurrentLocation?: () => void;
  placeholder?: string;
  inputId?: string;
  isLoading?: boolean;
  isLocating?: boolean;
  locationLabel?: string;
  className?: string;
  quickCities?: string[];
  showSuggestions?: boolean;
  fetchSuggestions?: (query: string, signal?: AbortSignal) => Promise<SuggestionItem[]>;
}

type SuggestionItem = {
  value: string;
  subtitle?: string;
  label?: string;
};

export function SearchBar({
  onSearch,
  onUseCurrentLocation,
  placeholder = "Search a city, PIN code, or coordinates",
  inputId,
  isLoading = false,
  isLocating = false,
  locationLabel = "Use current location",
  className = "",
  quickCities = [],
  showSuggestions = true,
  fetchSuggestions,
}: SearchBarProps) {
  const [query, setQuery] = useState("");
  const [isFocused, setIsFocused] = useState(false);
  const [remoteSuggestions, setRemoteSuggestions] = useState<SuggestionItem[]>([]);
  const [isFetchingSuggestions, setIsFetchingSuggestions] = useState(false);
  const [highlight, setHighlight] = useState(-1);
  const listId = useId();
  const requestRef = useRef<AbortController | null>(null);
  const debounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [recentSearches, setRecentSearches] = useState<string[]>(() => {
    if (typeof window === "undefined") return [];
    try {
      const raw = localStorage.getItem(RECENT_SEARCHES_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed)
        ? parsed.filter((item) => typeof item === "string").slice(0, MAX_RECENT)
        : [];
    } catch {
      return [];
    }
  });

  const persistRecent = useCallback((city: string) => {
    setRecentSearches((prev) => {
      const next = [city, ...prev.filter((item) => item.toLowerCase() !== city.toLowerCase())].slice(0, MAX_RECENT);
      try {
        localStorage.setItem(RECENT_SEARCHES_KEY, JSON.stringify(next));
      } catch {
        // ignore storage quota errors
      }
      return next;
    });
  }, []);

  useEffect(() => {
    return () => {
      if (debounceTimerRef.current) clearTimeout(debounceTimerRef.current);
      requestRef.current?.abort();
    };
  }, []);

  const requestRemoteSuggestions = useCallback(
    (inputValue: string) => {
      requestRef.current?.abort();
      setHighlight(-1);
      setRemoteSuggestions([]);
      if (debounceTimerRef.current) clearTimeout(debounceTimerRef.current);

      const trimmed = inputValue.trim();
      if (!fetchSuggestions || trimmed.length < 2) {
        setIsFetchingSuggestions(false);
        return;
      }

      setIsFetchingSuggestions(true);
      const controller = new AbortController();
      requestRef.current = controller;
      debounceTimerRef.current = setTimeout(async () => {
        try {
          const suggestions = await fetchSuggestions(trimmed, controller.signal);
          if (controller.signal.aborted) return;
          setRemoteSuggestions(suggestions.slice(0, 8));
        } catch {
          if (controller.signal.aborted) return;
          setRemoteSuggestions([]);
        } finally {
          if (!controller.signal.aborted) setIsFetchingSuggestions(false);
        }
      }, 220);
    },
    [fetchSuggestions],
  );

  const handleSubmit = useCallback(() => {
    const trimmed = query.trim();
    if (trimmed && !isLoading) {
      onSearch(trimmed);
      persistRecent(trimmed);
      setIsFocused(false);
      trackTaskComplete("find_safety", { method: "search_bar", city: trimmed });
    }
  }, [query, isLoading, onSearch, persistRecent]);

  const submitSuggestion = useCallback(
    (suggestion: { value: string }) => {
      setQuery(suggestion.value);
      onSearch(suggestion.value);
      persistRecent(suggestion.value);
      setIsFocused(false);
    },
    [onSearch, persistRecent],
  );

  const suggestions = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    const merged = [...recentSearches, ...quickCities, ...DEFAULT_POPULAR_CITIES];
    const unique = merged.filter((city, index) => merged.findIndex((x) => x.toLowerCase() === city.toLowerCase()) === index);

    const scored: Array<{ value: string; subtitle?: string }> = unique
      .map((city) => {
        const lower = city.toLowerCase();
        let score = 0;
        if (!normalizedQuery) {
          score = recentSearches.some((item) => item.toLowerCase() === lower) ? 90 : 60;
        } else if (lower === normalizedQuery) {
          score = 120;
        } else if (lower.startsWith(normalizedQuery)) {
          score = 100;
        } else if (lower.includes(normalizedQuery)) {
          score = 70;
        }

        if (recentSearches.some((item) => item.toLowerCase() === lower)) score += 8;
        if (quickCities.some((item) => item.toLowerCase() === lower)) score += 4;
        return { city, score };
      })
      .filter((item) => item.score > 0)
      .sort((a, b) => b.score - a.score)
      .slice(0, 8)
      .map((item) => ({ value: item.city, subtitle: undefined }));

    const remote = remoteSuggestions
      .filter((entry) => entry.value)
      .map((entry) => ({ value: entry.value, subtitle: entry.subtitle, label: entry.label }));

    const remoteByValue = new Set(remote.map((entry) => (entry.label ?? entry.value).toLowerCase()));
    const mergedSuggestions: SuggestionItem[] = [
      ...remote,
      ...scored.filter((entry) => !remoteByValue.has(entry.value.toLowerCase())),
    ];

    const deduped = mergedSuggestions.filter(
      (entry, index) =>
        mergedSuggestions.findIndex((item) => item.value.toLowerCase() === entry.value.toLowerCase()) === index,
    );

    return deduped.slice(0, 10);
  }, [quickCities, query, recentSearches, remoteSuggestions]);

  const groupedSuggestions = useMemo(() => {
    const recentSet = new Set(recentSearches.map((item) => item.toLowerCase()));
    const recent = suggestions.filter((entry) => recentSet.has(entry.value.toLowerCase())).slice(0, 4);
    const live = suggestions
      .filter((entry) => !!entry.subtitle && !recentSet.has(entry.value.toLowerCase()))
      .slice(0, 4);
    const popular = suggestions
      .filter((entry) => !entry.subtitle && !recentSet.has(entry.value.toLowerCase()))
      .slice(0, 4);
    return { recent, live, popular };
  }, [recentSearches, suggestions]);

  const showDropdown =
    showSuggestions &&
    isFocused &&
    (suggestions.length > 0 || isFetchingSuggestions || query.trim().length >= 2);
  const options = [...groupedSuggestions.recent, ...groupedSuggestions.live, ...groupedSuggestions.popular];
  const optionProps = (entry: SuggestionItem) => {
    const index = options.indexOf(entry);
    return {
      id: `${listId}-${index}`,
      role: "option",
      type: "button" as const,
      "aria-selected": highlight === index,
      tabIndex: -1,
      onMouseDown: (event: React.MouseEvent) => event.preventDefault(),
      onClick: () => submitSuggestion(entry),
    };
  };

  function handleKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      if (!options.length) return;
      event.preventDefault();
      setIsFocused(true);
      const offset = event.key === "ArrowDown" ? 1 : -1;
      setHighlight((previous) =>
        previous < 0
          ? offset === 1
            ? 0
            : options.length - 1
          : (previous + offset + options.length) % options.length,
      );
    } else if (event.key === "Enter") {
      event.preventDefault();
      const selected = showDropdown ? options[highlight] : undefined;
      if (selected) submitSuggestion(selected);
      else handleSubmit();
    } else if (event.key === "Escape") {
      setHighlight(-1);
      setIsFocused(false);
    }
  }

  return (
    <div className="relative w-full">
      <div
        className={`relative flex h-12 w-full items-center rounded-xl border border-border-default bg-bg-card transition-colors duration-150 focus-within:border-accent-primary/70 focus-within:ring-2 focus-within:ring-accent-primary/20 ${className}`}
      >
        <div className="flex items-center justify-center pl-3.5 text-text-muted">
          <MapPin size={17} aria-hidden="true" />
        </div>
        <input
          suppressHydrationWarning
          type="text"
          id={inputId}
          aria-label="City name"
          role={showSuggestions ? "combobox" : undefined}
          aria-autocomplete={showSuggestions ? "list" : undefined}
          aria-expanded={showSuggestions ? showDropdown : undefined}
          aria-controls={showDropdown ? listId : undefined}
          aria-activedescendant={showDropdown && options[highlight] ? `${listId}-${highlight}` : undefined}
          value={query}
          maxLength={120}
          onChange={(e) => {
            const nextValue = e.target.value;
            setQuery(nextValue);
            requestRemoteSuggestions(nextValue);
          }}
          onFocus={() => {
            setIsFocused(true);
            requestRemoteSuggestions(query);
            trackTaskStart("find_safety");
          }}
          onBlur={() => setTimeout(() => setIsFocused(false), 120)}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          className="h-full min-w-0 flex-1 bg-transparent px-3 text-sm text-text-primary placeholder-text-muted outline-none"
          disabled={isLoading}
        />
        {query.trim() && !isLoading && (
          <button
            type="button"
            suppressHydrationWarning
            onClick={() => {
              setQuery("");
              requestRemoteSuggestions("");
            }}
            className="flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-lg text-text-muted transition-colors hover:bg-bg-card-hover hover:text-text-primary"
            aria-label="Clear search"
          >
            <X size={14} aria-hidden="true" />
          </button>
        )}
        <button
          type="button"
          suppressHydrationWarning
          onClick={handleSubmit}
          disabled={isLoading || !query.trim()}
          className="mr-1.5 flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-lg bg-accent-primary text-accent-ink transition-all duration-150 hover:brightness-110 active:scale-95 disabled:cursor-not-allowed disabled:opacity-40"
          aria-label="Search"
        >
          {isLoading ? (
            <Loader2 size={16} className="animate-spin" aria-hidden="true" />
          ) : (
            <Search size={16} aria-hidden="true" />
          )}
        </button>
        {onUseCurrentLocation && (
          <button
            type="button"
            suppressHydrationWarning
            onClick={onUseCurrentLocation}
            disabled={isLoading || isLocating}
            className="mr-1.5 flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-lg border border-border-default bg-bg-secondary text-text-secondary transition-colors hover:border-border-light hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-40"
            aria-label={locationLabel}
            title={locationLabel}
          >
            {isLocating ? (
              <Loader2 size={15} className="animate-spin" aria-hidden="true" />
            ) : (
              <Navigation size={15} aria-hidden="true" />
            )}
          </button>
        )}
      </div>

      {showDropdown && (
        <div className="absolute left-0 right-0 top-[calc(100%+6px)] z-[60] rounded-xl border border-border-light bg-bg-card p-3 shadow-popover">
          <div className="mb-2 flex items-center justify-between px-1">
            <p className="text-[11px] font-medium uppercase tracking-wider text-text-muted">Suggestions</p>
            <p className="text-[11px] text-text-muted">Enter to search</p>
          </div>
          <div className="space-y-3" id={listId} role="listbox" aria-label="Location suggestions">
            {isFetchingSuggestions && (
              <div className="flex items-center gap-2 px-1 text-xs text-text-secondary">
                <Loader2 size={12} className="animate-spin text-accent-primary" aria-hidden="true" /> Finding locations…
              </div>
            )}

            {groupedSuggestions.recent.length > 0 && (
              <div>
                <p className="mb-1.5 px-1 text-[11px] font-medium text-text-muted">Recent</p>
                <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                  {groupedSuggestions.recent.map((entry) => (
                    <button
                      key={`recent-${entry.value}`}
                      {...optionProps(entry)}
                      className="flex cursor-pointer items-center justify-between gap-2 rounded-lg border border-border-default bg-bg-secondary/60 px-3 py-2 text-left text-sm text-text-primary transition-colors hover:border-border-light hover:bg-bg-card-hover aria-selected:border-accent-primary aria-selected:bg-accent-primary/10"
                    >
                      <span className="truncate">{entry.label ?? entry.value}</span>
                      <Clock3 size={13} className="shrink-0 text-text-muted" aria-hidden="true" />
                    </button>
                  ))}
                </div>
              </div>
            )}

            {groupedSuggestions.live.length > 0 && (
              <div>
                <p className="mb-1.5 px-1 text-[11px] font-medium text-text-muted">Matches</p>
                <div className="grid grid-cols-1 gap-1.5">
                  {groupedSuggestions.live.map((entry) => (
                    <button
                      key={`live-${entry.value}-${entry.subtitle || ""}`}
                      {...optionProps(entry)}
                      className="flex cursor-pointer items-center justify-between gap-2 rounded-lg border border-border-default bg-bg-secondary/60 px-3 py-2 text-left text-sm transition-colors hover:border-border-light hover:bg-bg-card-hover aria-selected:border-accent-primary aria-selected:bg-accent-primary/10"
                    >
                      <span className="min-w-0">
                        <span className="block truncate font-medium text-text-primary">{entry.label ?? entry.value}</span>
                        {entry.subtitle && <span className="block truncate text-xs text-text-secondary">{entry.subtitle}</span>}
                      </span>
                      <MapPin size={13} className="shrink-0 text-accent-primary" aria-hidden="true" />
                    </button>
                  ))}
                </div>
              </div>
            )}

            {groupedSuggestions.popular.length > 0 && (
              <div>
                <p className="mb-1.5 px-1 text-[11px] font-medium text-text-muted">Popular cities</p>
                <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                  {groupedSuggestions.popular.map((entry) => (
                    <button
                      key={`popular-${entry.value}`}
                      {...optionProps(entry)}
                      className="flex cursor-pointer items-center justify-between gap-2 rounded-lg border border-border-default bg-bg-secondary/60 px-3 py-2 text-left text-sm text-text-secondary transition-colors hover:border-border-light hover:bg-bg-card-hover hover:text-text-primary aria-selected:border-accent-primary aria-selected:bg-accent-primary/10"
                    >
                      <span className="truncate">{entry.label ?? entry.value}</span>
                      <Compass size={13} className="shrink-0 text-accent-primary" aria-hidden="true" />
                    </button>
                  ))}
                </div>
              </div>
            )}

            {!isFetchingSuggestions && suggestions.length === 0 && query.trim().length >= 2 && (
              <div className="px-1 text-xs text-text-secondary">
                No matching suggestions. Press Enter to search directly.
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
