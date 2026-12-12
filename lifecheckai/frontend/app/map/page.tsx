"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { useSafetyData } from "@/app/hooks/useSafetyData";
import { SearchBar } from "@/components/ui/SearchBar";
import { CrowdReportModal } from "@/components/realtime/CrowdReportModal";
import { GoogleMapCanvas } from "@/components/map/GoogleMapCanvas";
import { useRealtime } from "@/hooks/useRealtime";
import { getMapCityAqi, searchIndianLocations } from "@/lib/api/safety";
import { apiClient } from "@/lib/api/client";

const mapKey = process.env.NEXT_PUBLIC_LIFECHECK_KEYLESS === "1" ? "" : process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY ?? "";
interface FireDetection { latitude: number; longitude: number; acq_date: string; acq_time: string }

interface GoogleLatLng {
  lat: number;
  lng: number;
}

interface GoogleMapInstance {
  setCenter: (latLng: GoogleLatLng) => void;
  panTo: (latLng: GoogleLatLng) => void;
  setZoom: (zoom: number) => void;
}

interface GoogleOverlayInstance {
  setMap: (map: GoogleMapInstance | null) => void;
}

interface GoogleMapsAPI {
  maps: {
    Map: new (
      element: HTMLElement,
      options: {
        center: GoogleLatLng;
        zoom: number;
        mapTypeId?: string;
        streetViewControl?: boolean;
        fullscreenControl?: boolean;
        mapTypeControl?: boolean;
        styles?: Array<Record<string, unknown>>;
      },
    ) => GoogleMapInstance;
    Marker: new (options: {
      position: GoogleLatLng;
      map: GoogleMapInstance;
      title?: string;
      label?: { text: string; color: string; fontSize: string; fontWeight: string };
      icon?: {
        path: number;
        scale: number;
        fillColor: string;
        fillOpacity: number;
        strokeColor: string;
        strokeWeight: number;
      };
      zIndex?: number;
    }) => GoogleOverlayInstance;
    Circle: new (options: {
      map: GoogleMapInstance;
      center: GoogleLatLng;
      radius: number;
      fillColor: string;
      fillOpacity: number;
      strokeColor: string;
      strokeOpacity: number;
      strokeWeight: number;
    }) => GoogleOverlayInstance;
    SymbolPath: {
      CIRCLE: number;
    };
  };
}

interface WindowWithGoogle extends Window {
  google?: GoogleMapsAPI;
}

let googleMapsLoader: Promise<GoogleMapsAPI> | null = null;

function loadGoogleMapsApi(apiKey: string): Promise<GoogleMapsAPI> {
  if (googleMapsLoader) return googleMapsLoader;

  googleMapsLoader = new Promise((resolve, reject) => {
    const win = window as WindowWithGoogle;
    if (win.google?.maps) {
      resolve(win.google);
      return;
    }

    const existing = document.getElementById("google-maps-script");
    if (existing) {
      existing.addEventListener("load", () => {
        const loaded = (window as WindowWithGoogle).google;
        if (loaded?.maps) resolve(loaded);
        else reject(new Error("Google Maps failed to initialize"));
      });
      existing.addEventListener("error", () => reject(new Error("Google Maps script failed to load")));
      return;
    }

    const script = document.createElement("script");
    script.id = "google-maps-script";
    script.src = `https://maps.googleapis.com/maps/api/js?key=${apiKey}`;
    script.async = true;
    script.defer = true;
    script.onload = () => {
      const loaded = (window as WindowWithGoogle).google;
      if (loaded?.maps) resolve(loaded);
      else reject(new Error("Google Maps failed to initialize"));
    };
    script.onerror = () => reject(new Error("Google Maps script failed to load"));
    document.head.appendChild(script);
  });

  return googleMapsLoader;
}

function MapContent() {
  const router = useRouter();
  const requested = useSearchParams().get("city") ?? undefined;
  const { data, search: selectCity, error, loading } = useSafetyData(requested);
  const coordinates = data?.coordinates;
  const lat = coordinates?.lat;
  const lon = coordinates?.lon;
  const deviceLocation = !requested && ["coordinate_input", "browser_geolocation"].includes(data?.geocoding?.source ?? "");
  const { presence, crowdReports, activeUserCount, addCrowdReport } = useRealtime({ city: data?.city, lat, lon });
  const [showFires, setShowFires] = useState(false);
  const [mapError, setMapError] = useState("");
  const [map, setMap] = useState<GoogleMapInstance | null>(null);
  const holder = useRef<HTMLDivElement | null>(null);
  const google = useRef<GoogleMapsAPI | null>(null);
  const citiesQuery = useQuery({
    queryKey: ["map-city-aqi"], queryFn: ({ signal }) => getMapCityAqi(signal),
    staleTime: 300_000, refetchInterval: 300_000, retry: 1,
  });
  const cities = new Map((citiesQuery.data?.cities ?? []).map(row => [row.city, row.air]));
  if (data) {
    const defaultReading = cities.get(data.city);
    if (data.air_quality.aqi != null || !defaultReading) cities.set(data.city, data.air_quality);
  }
  const fires = useQuery({
    queryKey: ["fires", lat, lon],
    queryFn: ({ signal }) => apiClient<{ fires: FireDetection[]; available: boolean }>("/api/hazards/fires", {
      params: { lat, lon, radius_km: 300 }, signal,
    }),
    enabled: showFires && lat != null && lon != null, retry: false, staleTime: 60_000,
  });

  useEffect(() => {
    if (!mapKey || !holder.current) return;
    let active = true;
    loadGoogleMapsApi(mapKey).then(api => {
      if (!active || !holder.current) return;
      google.current = api;
      setMap(new api.maps.Map(holder.current, {
        center: { lat: 22.6, lng: 79.4 }, zoom: 4, streetViewControl: false, mapTypeControl: false,
      }));
    }).catch(() => {
      if (active) setMapError("Map imagery unavailable. City readings are still available.");
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!map || !google.current || lat == null || lon == null) return;
    map.panTo({ lat, lng: lon });
    map.setZoom(9);
    const marker = new google.current.maps.Marker({ map, position: { lat, lng: lon }, title: data?.city });
    return () => marker.setMap(null);
  }, [map, lat, lon, data?.city]);

  useEffect(() => {
    if (!map || !google.current || !showFires || !fires.data?.available) return;
    const maps = google.current.maps;
    const markers = fires.data.fires.map(row => new maps.Marker({
      map, position: { lat: row.latitude, lng: row.longitude }, title: `FIRMS detection · ${row.acq_date} UTC`,
      icon: { path: maps.SymbolPath.CIRCLE, scale: 5, fillColor: "#e4a251", fillOpacity: 1, strokeColor: "#182124", strokeWeight: 1 },
    }));
    return () => markers.forEach(marker => marker.setMap(null));
  }, [map, fires.data, showFires]);

  function search(city: string) {
    if (!city.trim()) return;
    selectCity(city);
    router.push(`/map?city=${encodeURIComponent(city.trim())}`);
  }

  return <div className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 sm:py-9">
    <header>
      <h1 className="text-3xl font-semibold tracking-tight">Conditions map</h1>
      <p className="mt-2 text-sm text-text-secondary">Choose a city to review its readings and nearby reports.</p>
    </header>
    <div className="grid gap-5 lg:grid-cols-[minmax(16rem,0.85fr)_minmax(0,2fr)]">
      <aside aria-label="City list" className="min-w-0 space-y-3">
        <SearchBar onSearch={search} placeholder="Search a place, PIN code or coordinates" fetchSuggestions={searchIndianLocations} />
        {citiesQuery.isPending && <p role="status" className="text-sm text-text-secondary">Loading city AQI…</p>}
        {citiesQuery.isError && <p role="status" className="text-sm text-text-secondary">City AQI feed temporarily unavailable.</p>}
        <ul className="divide-y divide-border-default rounded-xl border border-border-default">
          {[...cities].map(([city, current]) => {
            const badge = current.aqi == null ? "No current reading" : `AQI ${current.aqi}${current.source === "open_meteo" ? " · CAMS" : ""}`;
            return <li key={city}>
              <button type="button" aria-label={`${city}, ${badge}`} aria-current={data?.city === city ? "location" : undefined}
                onClick={() => search(data?.city === city ? requested ?? city : city)} className="flex w-full flex-wrap items-center justify-between gap-x-3 px-3 py-2.5 text-left hover:bg-white/5">
                <span>{city}</span>
                <span title={current.provenance ?? undefined} className="text-xs tabular-nums text-text-secondary">
                  {badge}
                </span>
              </button>
            </li>;
          })}
        </ul>
      </aside>
      <div className="min-w-0 space-y-4">
        {loading && <p role="status">Checking city conditions…</p>}
        {error && !data && <p role="status" className="text-warning">{error}</p>}
        {data && <section className="rounded-xl border border-border-default p-4">
          <h2 className="break-words text-xl font-semibold">{data.city}</h2>
          <p className="text-sm text-text-secondary">{data.formatted_address}</p>
          <p className="mt-2 text-sm tabular-nums">
            AQI {data.air_quality.aqi ?? "unavailable"} · {data.air_quality.category} ·{" "}
            {data.weather.temp_celsius == null ? "Temperature unavailable" : `${data.weather.temp_celsius} °C`}
          </p>
          {data.air_quality.provenance && <p className="mt-1 text-sm text-text-secondary">{data.air_quality.provenance}</p>}
          {data.air_quality.station_name && <p className="mt-1 text-sm text-text-secondary">
            {data.air_quality.station_name}{data.air_quality.station_distance_km == null ? "" : ` · ${data.air_quality.station_distance_km} km away`}
          </p>}
          <div className="mt-2 flex flex-wrap gap-3 text-sm text-accent-primary underline">
            <Link href={`/dashboard?city=${encodeURIComponent(requested ?? data.city)}`}>Open dashboard</Link>
            <Link href={`/water?city=${encodeURIComponent(requested ?? data.city)}`}>Check groundwater</Link>
          </div>
        </section>}
        <GoogleMapCanvas apiKey={mapKey} mapInitError={mapError} mapHolderRef={node => { holder.current = node; }} mapInstance={map} presence={presence} crowdReports={crowdReports} lat={deviceLocation ? undefined : lat} lon={deviceLocation ? undefined : lon} />
        <div className="space-y-2 text-sm">
          <p className="text-text-secondary">Map layers · provider observations, unverified community reports, and NASA FIRMS satellite detections.</p>
          <p className="text-text-secondary">{activeUserCount == null ? "Viewer count unavailable" : `${activeUserCount} viewers`}</p>
          {data && lat != null && lon != null && <div className="flex flex-wrap gap-3">
            <label className="flex items-center gap-2"><input type="checkbox" checked={showFires} onChange={event => setShowFires(event.target.checked)} /> NASA FIRMS detections</label>
            {data.city !== "Selected coordinates" && lat != null && lon != null && (
              <CrowdReportModal key={data.city} city={data.city} lat={Number(lat.toFixed(2))}
                lon={Number(lon.toFixed(2))} onSubmit={addCrowdReport} />
            )}
          </div>}
          {showFires && data && <p role="status" className="text-text-secondary">{fires.isPending ? "Loading satellite detections…" :
            fires.isError || !fires.data?.available ? "Satellite feed unavailable." : `${fires.data.fires.length} satellite detections returned within 300 km.`}</p>}
          {crowdReports.length > 0 && <ul className="divide-y divide-border-default">
            {crowdReports.slice(0, 5).map(row => <li className="py-2" key={row.id}>
              <span className="font-medium">Unverified community report · {row.city}</span>
              <p className="break-words text-text-secondary">{row.description || row.type.replaceAll("_", " ")}</p>
            </li>)}
          </ul>}
        </div>
      </div>
    </div>
  </div>;
}

export default function MapPage() {
  return <Suspense fallback={<p className="p-4" role="status">Loading map…</p>}><MapContent /></Suspense>;
}
