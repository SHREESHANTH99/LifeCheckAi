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
  lat?: number;
  lon?: number;
}

export function GoogleMapCanvas({
  apiKey,
  mapInitError,
  mapHolderRef,
  presence,
  crowdReports,
  mapInstance,
  lat,
  lon,
}: GoogleMapCanvasProps) {
  const preview = lat != null && lon != null && new URLSearchParams({
    bbox: [lon - 0.3, lat - 0.2, lon + 0.3, lat + 0.2].join(","),
    marker: [lat, lon].join(","),
    layer: "mapnik",
  }).toString();
  return (
    <div className="relative overflow-hidden rounded-xl border border-border-default">
      {apiKey && !mapInitError ? (
        <div className="relative h-[320px] w-full sm:h-[480px]">
          <div ref={mapHolderRef} className="w-full h-full" />
          <UserPresenceMarkers presence={presence} map={mapInstance} />
          <CrowdReportMarkers reports={crowdReports} map={mapInstance} />
        </div>
      ) : preview ? (
        <iframe title="Map of the selected location" className="h-[320px] w-full sm:h-[480px]"
          src={`https://www.openstreetmap.org/export/embed.html?${preview}`} loading="lazy" />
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
