"use client";

import { RefreshCw } from "lucide-react";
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
  placeholder = "Search another city...",
}: DashboardSearchBarProps) {
  return (
    <div className="sticky top-16 z-30 bg-bg-secondary/90 backdrop-blur-md border-b border-border-default px-4 sm:px-8 lg:px-16 py-3">
      <div className="max-w-7xl mx-auto flex flex-col sm:flex-row items-center gap-4">
        <div className="flex-1 w-full">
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
          <div className="flex items-center gap-3 text-sm shrink-0">
            {watcherCount != null && <span className="text-text-muted">{watcherCount} viewers</span>}
            <button
              type="button"
              onClick={onRefresh}
              disabled={loading}
              className="p-2 rounded-lg hover:bg-white/5 text-text-muted hover:text-text-primary transition-colors cursor-pointer"
              aria-label="Refresh safety data"
              title="Refresh"
            >
              <RefreshCw size={16} aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
