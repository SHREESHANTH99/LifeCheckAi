import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SafetyProvider } from "@/app/context/SafetyContext";
import { useSafetyData } from "@/app/hooks/useSafetyData";

afterEach(() => vi.unstubAllGlobals());

function wrapSafety(client: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}><SafetyProvider>{children}</SafetyProvider></QueryClientProvider>;
  };
}

it("keeps the route city when the earlier request finishes last", async () => {
  const complete = new Map<string, (response: Response) => void>();
  const fetchMock = vi.fn((url: string) => new Promise<Response>((resolve) => {
    const city = new URL(url).searchParams.get("city");
    if (city) complete.set(city, resolve);
  }));
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient();
  const { result, rerender, unmount } = renderHook(({ city }) => useSafetyData(city), {
    initialProps: { city: "Delhi" }, wrapper: wrapSafety(client),
  });
  await waitFor(() => expect(complete.has("Delhi")).toBe(true));
  rerender({ city: "Mumbai" });
  await waitFor(() => expect(complete.has("Mumbai")).toBe(true));

  await act(async () => complete.get("Mumbai")?.(Response.json({ city: "Mumbai" })));
  await waitFor(() => expect(result.current.data?.city).toBe("Mumbai"));
  await act(async () => complete.get("Delhi")?.(Response.json({ city: "Delhi" })));
  expect(result.current.data?.city).toBe("Mumbai");
  expect(fetchMock).toHaveBeenCalledTimes(2);

  unmount();
  client.clear();
});

it("keeps manual city search available after device permission is denied", async () => {
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ city: "Delhi" }));
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("navigator", Object.assign(Object.create(navigator), {
    geolocation: {
      getCurrentPosition: (_success: PositionCallback, failure: PositionErrorCallback) => failure(
        { code: 1, message: "Permission denied" } as GeolocationPositionError,
      ),
    },
  }));
  const client = new QueryClient();
  const { result, unmount } = renderHook(() => useSafetyData(), { wrapper: wrapSafety(client) });

  await act(() => result.current.locateMe());
  expect(result.current.error).toBe("Location unavailable. Search for an Indian city instead.");
  expect(fetchMock).not.toHaveBeenCalled();
  act(() => result.current.search("Delhi"));
  await waitFor(() => expect(result.current.data?.city).toBe("Delhi"));
  expect(result.current.error).toBeNull();
  expect(fetchMock).toHaveBeenCalledTimes(1);
  unmount();
  client.clear();
});
