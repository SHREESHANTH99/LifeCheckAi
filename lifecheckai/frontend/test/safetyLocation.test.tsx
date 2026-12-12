import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SafetyProvider } from "@/app/context/SafetyContext";
import { useSafetyData } from "@/app/hooks/useSafetyData";

afterEach(() => vi.unstubAllGlobals());

it("keeps the route city when the earlier request finishes last", async () => {
  const complete = new Map<string, (response: Response) => void>();
  const fetchMock = vi.fn((url: string) => new Promise<Response>((resolve) => {
    const city = new URL(url).searchParams.get("city");
    if (city) complete.set(city, resolve);
  }));
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient();
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}><SafetyProvider>{children}</SafetyProvider></QueryClientProvider>;
  }

  const { result, rerender, unmount } = renderHook(({ city }) => useSafetyData(city), {
    initialProps: { city: "Delhi" }, wrapper: Wrapper,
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
