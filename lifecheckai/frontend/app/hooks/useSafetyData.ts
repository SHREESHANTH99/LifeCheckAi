"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useSafety } from "@/app/context/SafetyContext";
import { useSafetyCityQuery } from "@/hooks/queries/useSafetyQuery";
import { getSafetyByCoordinates } from "@/lib/api/safety";
import { safetyKeys } from "@/hooks/queries/queryKeys";
import type { SafetyData } from "@/types";
import { showToast } from "@/components/ui/Toast";

export function useSafetyData(requestedCity?: string, onLocated?: () => void) {
  const { state, dispatch } = useSafety();
  const queryClient = useQueryClient();
  const [isLocating, setIsLocating] = useState(false);
  const [locationError, setLocationError] = useState<string | null>(null);
  const locationRequest = useRef(0);
  const selectedCity = requestedCity ?? state.city;
  const deviceMode = !requestedCity && state.deviceMode;
  const query = useSafetyCityQuery(deviceMode ? null : selectedCity);
  const queryData = query.data;

  useEffect(() => {
    if (requestedCity) {
      dispatch({ type: "SET_CITY", payload: requestedCity });
    }
  }, [dispatch, requestedCity]);

  useEffect(() => {
    if (!deviceMode && queryData) {
      dispatch({ type: "SET_DATA", payload: queryData as unknown as SafetyData, forCity: selectedCity });
    }
  }, [deviceMode, dispatch, queryData, selectedCity]);

  useEffect(() => {
    locationRequest.current += 1;
    return () => { locationRequest.current += 1; };
  }, [selectedCity]);

  const search = useCallback((cityName: string) => {
    const trimmed = cityName.trim();
    if (!trimmed) return;
    locationRequest.current += 1;
    setLocationError(null);
    setIsLocating(false);
    dispatch({ type: "SET_CITY", payload: trimmed });
  }, [dispatch]);

  const refetch = query.refetch;
  const refresh = useCallback(() => {
    if (selectedCity && !deviceMode) void refetch();
  }, [deviceMode, refetch, selectedCity]);

  const locateMe = useCallback(async () => {
    const instruction = "Location unavailable. Search for an Indian city instead.";
    if (!navigator.geolocation) {
      setLocationError(instruction);
      return;
    }

    const request = ++locationRequest.current;
    setLocationError(null);
    setIsLocating(true);
    try {
      const position = await new Promise<GeolocationPosition>((resolve, reject) => {
        navigator.geolocation.getCurrentPosition(resolve, reject, {
          enableHighAccuracy: false, timeout: 10000, maximumAge: 60000,
        });
      });
      if (request !== locationRequest.current) return;
      const { latitude: lat, longitude: lon } = position.coords;
      const result = await queryClient.fetchQuery({
        queryKey: safetyKeys.coordinates(lat, lon),
        queryFn: () => getSafetyByCoordinates(lat, lon),
        staleTime: 60_000,
      });
      if (request !== locationRequest.current) return;
      dispatch({ type: "SET_DEVICE_DATA", payload: result as unknown as SafetyData });
      onLocated?.();
    } catch (error) {
      if (request !== locationRequest.current) return;
      const message = error instanceof Error ? error.message : instruction;
      setLocationError(message);
      showToast("error", message);
    } finally {
      setIsLocating(false);
    }
  }, [dispatch, onLocated, queryClient]);

  const data = deviceMode ? state.safetyData : (queryData as unknown as SafetyData | undefined) ?? null;
  return {
    data,
    loading: isLocating || (query.isLoading && !data),
    isFetching: query.isFetching,
    isLocating,
    error: locationError || query.error?.message || null,
    city: data?.city ?? selectedCity,
    lastUpdated: deviceMode ? state.lastUpdated : query.dataUpdatedAt ? new Date(query.dataUpdatedAt) : null,
    search,
    refresh,
    locateMe,
  };
}
