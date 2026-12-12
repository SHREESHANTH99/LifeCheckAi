import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import MapPage from "@/app/map/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams({ city: "Gwalior" }),
}));
vi.mock("@/app/hooks/useSafetyData", () => ({
  useSafetyData: () => ({
    data: {
      city: "Gwalior", formatted_address: "Gwalior, Madhya Pradesh, India",
      air_quality: { aqi: 81, category: "Satisfactory", source: "open_meteo", provenance: "CAMS estimate" },
      weather: { temp_celsius: 24 },
    },
  }),
}));
vi.mock("@/hooks/useRealtime", () => ({
  useRealtime: () => ({ presence: [], crowdReports: [], activeUserCount: null }),
}));

afterEach(() => vi.unstubAllGlobals());

it("renders all seven live city badges and adds the searched city's reading and links", async () => {
  const defaults = ["Delhi", "Mumbai", "Bengaluru", "Chennai", "Kolkata", "Pune", "Hyderabad"];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    expect(new URL(url).pathname).toBe("/api/cities/aqi");
    return Response.json({ cities: defaults.map((city, index) => ({ city, air: { aqi: 60 + index, source: "open_meteo" } })) });
  }));
  render(<QueryClientProvider client={new QueryClient()}><MapPage /></QueryClientProvider>);
  const sidebar = within(screen.getByRole("complementary", { name: "City list" }));
  await sidebar.findByRole("button", { name: /Delhi, AQI 60/ });
  defaults.forEach((city, index) =>
    expect(sidebar.getByRole("button", { name: new RegExp(`${city}, AQI ${60 + index}.*CAMS`) })).toBeVisible(),
  );
  expect(sidebar.getByRole("button", { name: /Gwalior, AQI 81.*CAMS/ })).toHaveAttribute("aria-current", "location");
  expect(screen.getByText(/24 °C/)).toBeVisible();
  expect(screen.getByRole("link", { name: "Open dashboard" })).toHaveAttribute("href", "/dashboard?city=Gwalior");
  expect(screen.getByRole("link", { name: "Check groundwater" })).toHaveAttribute("href", "/water?city=Gwalior");
});
