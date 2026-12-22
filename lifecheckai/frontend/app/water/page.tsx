"use client";

import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { DomesticWaterExperience } from "@/components/water/DomesticWaterExperience";
import { WaterStationExplorer } from "@/components/water/WaterStationExplorer";

function WaterRoute() {
  const params = useSearchParams();
  const city = params.get("city")?.trim() || "Delhi";
  const requestedState = params.get("state")?.trim() ?? "";
  const [explorerOpened, setExplorerOpened] = useState(false);

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6 px-4 py-6 sm:px-8 sm:py-9">
      <DomesticWaterExperience key={city} initialCity={city} />
      <details className="rounded-card border border-border-default bg-bg-card p-5 shadow-card"
        open={requestedState ? true : undefined}
        onToggle={event => { if (event.currentTarget.open) setExplorerOpened(true); }}>
        <summary className="cursor-pointer text-sm font-semibold text-text-primary">Explore historical CPCB trends (2016–2024 chart &amp; station records)</summary>
        {(explorerOpened || requestedState) && <WaterStationExplorer key={requestedState} requestedState={requestedState} />}
      </details>
    </div>
  );
}

export default function WaterPage() {
  return <Suspense fallback={<p role="status" className="p-6">Loading groundwater records…</p>}><WaterRoute /></Suspense>;
}
