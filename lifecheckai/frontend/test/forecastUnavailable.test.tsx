import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SafetyTimeline } from "@/components/forecast/SafetyTimeline";
import type { SafetyData } from "@/types";

afterEach(() => vi.unstubAllGlobals());

it("shows no hourly recommendations when the forecast service is unavailable", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 503 })));
  const client = new QueryClient();
  const delhi = { city: "Delhi", coordinates: { lat: 28.6139, lon: 77.209 } } as SafetyData;
  const view = render(
    <QueryClientProvider client={client}><SafetyTimeline currentData={delhi} /></QueryClientProvider>,
  );

  expect(await screen.findByText("Forecast unavailable for Delhi.")).toBeDefined();
  expect(screen.queryByText(/lowest-risk window/i)).toBeNull();
  expect(screen.queryByRole("table")).toBeNull();
  view.unmount();
  client.clear();
});
