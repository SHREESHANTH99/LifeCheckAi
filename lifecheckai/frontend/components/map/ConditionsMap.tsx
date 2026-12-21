"use client";

import { useEffect, useRef, useState } from "react";
import type { LayerGroup, Map as LeafletMap } from "leaflet";
import type { CrowdReport, UserPresence } from "@/lib/realtime-api";
import "leaflet/dist/leaflet.css";

type Position = { lat: number; lon: number };
type AirMarker = Position & { city: string; aqi: number | null; source?: string | null };
export type FireDetection = { latitude: number; longitude: number; acq_date: string; acq_time: string };

interface Props {
  selected?: Position & { city: string };
  cities: AirMarker[];
  fires: FireDetection[];
  reports: CrowdReport[];
  presence: UserPresence[];
  onSelect: (city: string) => void;
  onVote: (reportId: string) => Promise<CrowdReport | null>;
}

type MapState = { leaflet: typeof import("leaflet"); map: LeafletMap; points: LayerGroup };

export function ConditionsMap({ selected, cities, fires, reports, presence, onSelect, onVote }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const [runtime, setRuntime] = useState<MapState>();
  const [error, setError] = useState("");
  useEffect(() => {
    let disposed = false;
    let map: LeafletMap | undefined;
    let observer: ResizeObserver | undefined;
    void import("leaflet").then(leaflet => {
      const node = container.current;
      if (disposed || !node) return;
      map = leaflet.map(node, { scrollWheelZoom: false }).setView([22.6, 79.4], 5);
      const tiles = leaflet.tileLayer(
        process.env.NEXT_PUBLIC_MAP_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        {
          maxZoom: 19,
          attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
          referrerPolicy: "strict-origin-when-cross-origin",
        },
      ).addTo(map);
      tiles.on("tileerror", () => setError("Map tiles temporarily unavailable. Map markers remain available."));
      tiles.on("tileload", () => setError(""));
      if (typeof ResizeObserver !== "undefined") {
        observer = new ResizeObserver(() => map?.invalidateSize({ pan: false }));
        observer.observe(node);
      }
      setRuntime({ leaflet, map, points: leaflet.layerGroup().addTo(map) });
    }).catch(() => {
      if (!disposed) setError("The map could not be loaded.");
    });
    return () => {
      disposed = true;
      observer?.disconnect();
      map?.remove();
    };
  }, []);

  const latitude = selected?.lat;
  const longitude = selected?.lon;
  useEffect(() => {
    if (latitude != null && longitude != null) runtime?.map.setView([latitude, longitude], 9);
  }, [runtime, latitude, longitude]);

  useEffect(() => {
    if (!runtime) return;
    const { leaflet, points } = runtime;
    function marker(position: Position, title: string, color: string, detail?: string, action?: HTMLButtonElement) {
      if (!Number.isFinite(position.lat) || !Number.isFinite(position.lon)) return;
      const dot = document.createElement("span");
      dot.style.cssText = "display:block;width:100%;height:100%;border:2px solid #111827;border-radius:100%;box-shadow:0 0 0 1px white";
      dot.style.backgroundColor = color;
      const pin = leaflet.marker([position.lat, position.lon], {
        title, alt: title,
        icon: leaflet.divIcon({ className: "", html: dot, iconSize: [17, 17], iconAnchor: [8, 8] }),
      }).addTo(points);
      const content = document.createElement("div");
      const heading = document.createElement("strong");
      heading.textContent = title;
      content.append(heading);
      if (detail) {
        const caption = document.createElement("p");
        caption.textContent = detail;
        content.append(caption);
      }
      if (action) content.append(action);
      pin.bindPopup(content);
    }

    for (const city of cities) {
      if (city.city === selected?.city) continue;
      const aqi = city.aqi == null ? "AQI unavailable" : `AQI ${city.aqi}`;
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Show city conditions";
      button.addEventListener("click", () => onSelect(city.city));
      marker(city, city.city, "#0891b2", city.source === "open_meteo" ? `${aqi} · CAMS estimate` : aqi, button);
    }
    for (const visitor of presence) {
      if (visitor.lat != null && visitor.lon != null)
        marker({ lat: visitor.lat, lon: visitor.lon }, visitor.city, "#8b5cf6", "Viewer presence at the public city center");
    }
    for (const report of reports) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Helpful";
      button.addEventListener("click", async () => {
        button.disabled = true;
        if (await onVote(report.id)) button.textContent = "Vote recorded";
        else {
          button.disabled = false;
          button.textContent = "Retry vote";
        }
      });
      marker(report, `Unverified · ${report.type.replaceAll("_", " ")}`, "#fb7185",
        `${report.description || report.city} · ${report.upvotes} helpful votes`, button);
    }
    for (const fire of fires) {
      marker({ lat: fire.latitude, lon: fire.longitude }, "NASA FIRMS detection", "#f59e0b",
        `${fire.acq_date} · ${fire.acq_time} UTC`);
    }
    if (selected) marker(selected, selected.city, "#14b8a6", "Selected location");
    return () => { points.clearLayers(); };
  }, [runtime, selected, cities, fires, reports, presence, onSelect, onVote]);

  return <div className="relative isolate overflow-hidden rounded-xl border border-border-default">
    <div ref={container} className="h-[320px] w-full bg-bg-card sm:h-[480px]" aria-label="Environmental conditions map" />
    {error && <p role="status" className="border-t border-border-default p-2 text-sm text-text-secondary">{error}</p>}
  </div>;
}
