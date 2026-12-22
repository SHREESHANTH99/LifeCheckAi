import { useQuery } from "@tanstack/react-query";
import { safetyKeys } from "./queryKeys";
import { getSafetyByCity } from "@/lib/api/safety";
import { ApiError } from "@/lib/api/client";

export function useSafetyCityQuery(city: string | null | undefined) {
  const normalizedCity = city?.trim();

  return useQuery({
    queryKey: safetyKeys.city(normalizedCity || ""),
    queryFn: ({ signal }) => getSafetyByCity(normalizedCity!, signal),
    enabled: Boolean(normalizedCity && normalizedCity.length > 0),
    staleTime: 60 * 1000,
    gcTime: 10 * 60 * 1000,
    refetchInterval: 60 * 1000,
    retry: (failureCount, error) => {
      return failureCount < 1 && (!(error instanceof ApiError) || [502, 503, 504].includes(error.status));
    },
    retryDelay: 1500,
  });
}
