"use client";

import { RefreshCw, Users } from "lucide-react";
import { SearchBar } from "@/components/ui/SearchBar";
import type { SafetyData } from "@/types";

interface DashboardSearchBarProps {
  data: SafetyData | null;
  loading: boolean;
  isLocating: boolean;
  watcherCount: number | null;
  quickCities: string[];
  onSearch: (city: string) => void;
  onLocate: () => void;
  onRefresh: () => void;
  fetchSuggestions: (q: string) => Promise<Array<{ value: string; subtitle?: string }>>;
  placeholder?: string;
}

export function DashboardSearchBar({
  data,
  loading,
  isLocating,
  watcherCount,
  quickCities,
  onSearch,
  onLocate,
  onRefresh,
  fetchSuggestions,
  placeholder = "City, PIN, or coordinates",
}: DashboardSearchBarProps) {
  return (
    <div className="sticky top-16 z-30 border-b border-border-default bg-bg-primary/90 px-4 py-3 backdrop-blur-md sm:px-8">
      <div className="mx-auto flex max-w-7xl items-center gap-2.5 sm:gap-4">
        <div className="min-w-0 flex-1">
          <SearchBar
            onSearch={onSearch}
            onUseCurrentLocation={onLocate}
            placeholder={placeholder}
            isLocating={isLocating}
            quickCities={quickCities}
            fetchSuggestions={fetchSuggestions}
          />
        </div>
        {data && (
          <div className="flex shrink-0 items-center gap-2 text-xs sm:gap-3">
            {watcherCount != null && (
              <span className="hidden items-center gap-1.5 rounded-lg border border-border-default bg-bg-card px-2.5 py-2 text-text-secondary sm:inline-flex">
                <Users size={13} className="text-accent-primary" aria-hidden="true" />
                {watcherCount} {watcherCount === 1 ? "viewer" : "viewers"}
              </span>
            )}
            <button
              type="button"
              onClick={onRefresh}
              disabled={loading}
              className="flex h-12 w-12 shrink-0 cursor-pointer items-center justify-center rounded-xl border border-border-default bg-bg-card text-text-secondary transition-colors hover:border-border-light hover:text-text-primary disabled:opacity-50"
              aria-label="Refresh safety data"
              title="Refresh latest readings"
            >
              <RefreshCw size={16} className={loading ? "animate-spin text-accent-primary" : ""} aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
