"use client";

import { MapPin } from "lucide-react";
import { UserPresenceMarkers } from "@/components/realtime/UserPresenceMarkers";
import { CrowdReportMarkers } from "@/components/realtime/CrowdReportMarkers";
import type { CrowdReport, UserPresence } from "@/lib/realtime-api";

interface GoogleMapCanvasProps {
  apiKey: string;
  mapInitError: string | null;
  mapHolderRef: (node: HTMLDivElement | null) => void;
  presence: UserPresence[];
  crowdReports: CrowdReport[];
  mapInstance: unknown;
}

export function GoogleMapCanvas({
  apiKey,
  mapInitError,
  mapHolderRef,
  presence,
  crowdReports,
  mapInstance,
}: GoogleMapCanvasProps) {
  return (
    <div className="relative overflow-hidden rounded-xl border border-border-default">
      {apiKey ? (
        <div className="relative h-[320px] w-full sm:h-[480px]">
          <div ref={mapHolderRef} className="w-full h-full" />
          {mapInitError && (
            <div className="absolute inset-0 bg-bg-primary/80 flex items-center justify-center">
              <div className="text-center px-6 glass p-6 rounded-2xl">
                <p className="text-sm text-unsafe">{mapInitError}</p>
                <p className="text-xs text-text-muted mt-2">
                  Please verify your Google Maps key.
                </p>
              </div>
            </div>
          )}
          <UserPresenceMarkers presence={presence} map={mapInstance} />
          <CrowdReportMarkers reports={crowdReports} map={mapInstance} />
        </div>
      ) : (
        <div className="bg-bg-card p-5">
          <div className="space-y-2">
            <MapPin size={21} className="text-text-secondary" aria-hidden="true" />
            <p className="font-medium">Map imagery unavailable</p>
            <p className="text-sm text-text-secondary">Search or select a city to view its available readings.</p>
          </div>
        </div>
      )}
    </div>
  );
}
