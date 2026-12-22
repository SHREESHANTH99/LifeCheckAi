import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { readingNumber, showReading } from "@/components/water/domesticWaterDisplay";
import { MonitoredCityGrid } from "@/components/dashboard/MonitoredCityGrid";
import { VoiceSettingsPanel } from "@/components/voice/VoiceSettingsPanel";
import { VoiceProvider } from "@/app/context/VoiceContext";
import { ThemeProvider, useTheme } from "@/app/context/ThemeContext";

describe("human-centered UI bug fixes and accessibility regressions", () => {
  it("formats groundwater readings to clean human precision without raw float noise", () => {
    expect(readingNumber(7.1300001)).toBe("7.13");
    expect(readingNumber(0.34326324)).toBe("0.343");
    expect(readingNumber(8.0548926)).toBe("8.05");
    expect(showReading(3048.9657, "mg/L")).toBe("3,049 mg/L");
    expect(showReading(0.4, "m/yr")).toBe("0.4 m/yr");
    expect(showReading(420, "mg/L")).toBe("420 mg/L");
  });

  it("renders MonitoredCityGrid without nested interactive button elements", () => {
    const { container } = render(
      <MonitoredCityGrid
        entries={[
          {
            city: "Delhi",
            verdict: "UNSAFE",
            summary: "Elevated risk",
            aqi: 320,
            temp: 18,
            humidity: 60,
            pollenLevel: "",
            source: "live",
            updatedAt: Date.now(),
          },
        ]}
        currentCity="Mumbai"
        onSearch={vi.fn()}
        onAdd={vi.fn()}
        onRemove={vi.fn()}
      />,
    );

    expect(container.querySelectorAll("button button, button [role='button']")).toHaveLength(0);
    expect(screen.getByRole("button", { name: /Remove Delhi/ })).toBeVisible();
  });

  it("exposes accessible switch roles in VoiceSettingsPanel without misleading ElevenLabs requirement copy", async () => {
    render(
      <VoiceProvider>
        <VoiceSettingsPanel embedded />
      </VoiceProvider>,
    );

    const toggle = screen.getByRole("button", { name: /Voice settings/i });
    fireEvent.click(toggle);
    const switches = await screen.findAllByRole("switch");
    expect(switches).toHaveLength(2);
    expect(screen.queryByText(/require ElevenLabs API key/i)).toBeNull();
  });

  it("switches cleanly between pure-black dark mode and light mode and persists preference", () => {
    localStorage.removeItem("lifecheck_theme");
    function ThemeProbe() {
      const { theme, toggleTheme } = useTheme();
      return (
        <button type="button" onClick={toggleTheme}>
          Theme: {theme}
        </button>
      );
    }

    render(
      <ThemeProvider>
        <ThemeProbe />
      </ThemeProvider>,
    );

    const button = screen.getByRole("button", { name: "Theme: dark" });
    expect(document.documentElement.dataset.theme).toBe("dark");

    fireEvent.click(button);
    expect(screen.getByRole("button", { name: "Theme: light" })).toBeVisible();
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(localStorage.getItem("lifecheck_theme")).toBe("light");

    fireEvent.click(button);
    expect(screen.getByRole("button", { name: "Theme: dark" })).toBeVisible();
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("lifecheck_theme")).toBe("dark");
  });
});
