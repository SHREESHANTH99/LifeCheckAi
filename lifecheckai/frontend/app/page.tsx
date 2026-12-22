"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Droplets, Map, MessageSquare, TriangleAlert, ShieldCheck } from "lucide-react";
import { SearchBar } from "@/components/ui/SearchBar";
import { searchIndianLocations } from "@/lib/api/safety";

const cities = ["Delhi", "Mumbai", "Bengaluru", "Chennai", "Hyderabad", "Kolkata"];

const destinations = [
  {
    href: "/water",
    label: "Groundwater & household impact",
    detail: "Check regional CGWB borewell chemistry, BIS IS 10500 limits, and home treatment guidance.",
    Icon: Droplets,
  },
  {
    href: "/map",
    label: "Hazard & conditions map",
    detail: "Compare city air quality, NASA FIRMS satellite fire detections, and community reports.",
    Icon: Map,
  },
  {
    href: "/alerts",
    label: "Environmental alerts",
    detail: "Track NDMA SACHET official bulletins alongside live local condition flags.",
    Icon: TriangleAlert,
  },
  {
    href: "/chat",
    label: "Grounded safety assistant",
    detail: "Ask plain-language questions backed by live measurements and cited public feeds.",
    Icon: MessageSquare,
  },
];

export default function HomePage() {
  const router = useRouter();
  const dashboard = (city: string) => `/dashboard?city=${encodeURIComponent(city)}`;

  function handleLocate() {
    router.push("/dashboard");
    setTimeout(() => window.dispatchEvent(new CustomEvent("lifecheck:locate-me")), 200);
  }

  return (
    <div className="mx-auto w-full max-w-6xl px-4 py-12 sm:px-8 sm:py-20">
      <section className="max-w-3xl">
        <p className="inline-flex items-center gap-2 rounded-full border border-border-default bg-bg-card px-3 py-1 text-xs font-medium text-text-secondary">
          <ShieldCheck size={14} className="text-accent-primary" aria-hidden="true" />
          Pan-India environmental &amp; groundwater intelligence
        </p>
        <h1 className="mt-5 text-balance text-4xl font-semibold tracking-tight text-text-primary sm:text-5xl sm:leading-[1.12]">
          Check conditions in your city before stepping out
        </h1>
        <p className="mt-4 max-w-2xl text-base leading-7 text-text-secondary sm:text-lg">
          Look up live air quality, weather, hourly outdoor safety windows, and regional borewell water quality—with
          clear data sources and honest uncertainty.
        </p>

        <div className="mt-8 max-w-xl">
          <label htmlFor="home-city" className="mb-2 block text-sm font-medium text-text-primary">
            City, PIN code, or coordinates
          </label>
          <SearchBar
            inputId="home-city"
            onSearch={(city) => router.push(dashboard(city))}
            onUseCurrentLocation={handleLocate}
            fetchSuggestions={searchIndianLocations}
            quickCities={cities}
            placeholder="Try Delhi, Bengaluru, 110001, or 28.61, 77.20"
          />
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2" aria-label="Popular cities">
          <span className="mr-1 text-xs font-medium text-text-muted">Quick lookup:</span>
          {cities.map((city) => (
            <Link
              key={city}
              href={dashboard(city)}
              prefetch={false}
              className="rounded-full border border-border-default bg-bg-card px-3.5 py-1.5 text-sm text-text-secondary transition-colors hover:border-accent-primary/60 hover:bg-bg-card-hover hover:text-text-primary"
            >
              {city}
            </Link>
          ))}
        </div>
      </section>

      <section aria-label="Explore LifeCheck AI" className="mt-14">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-text-muted">Explore modules</h2>
        <nav aria-label="Explore LifeCheck AI" className="mt-4 grid gap-4 sm:grid-cols-2">
          {destinations.map(({ href, label, detail, Icon }) => (
            <Link
              href={href}
              key={href}
              className="group flex items-start gap-4 rounded-card border border-border-default bg-bg-card p-5 shadow-card transition-colors hover:border-accent-primary/50 hover:bg-bg-card-hover"
            >
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-border-default bg-bg-secondary text-accent-primary transition-colors group-hover:border-accent-primary/40">
                <Icon aria-hidden="true" size={19} />
              </div>
              <span className="min-w-0 grow">
                <span className="block font-semibold text-text-primary">{label}</span>
                <span className="mt-1 block text-sm leading-relaxed text-text-secondary">{detail}</span>
              </span>
              <ArrowRight
                aria-hidden="true"
                className="mt-1 shrink-0 text-text-muted transition-transform group-hover:translate-x-0.5 group-hover:text-accent-primary"
                size={17}
              />
            </Link>
          ))}
        </nav>
      </section>

      <section aria-label="Data integrity overview" className="mt-12 grid gap-4 rounded-card border border-border-default bg-bg-card/60 p-5 sm:grid-cols-3">
        <div>
          <p className="text-sm font-semibold text-text-primary">Verified public feeds</p>
          <p className="mt-1 text-xs leading-relaxed text-text-secondary">
            Combines OpenAQ ground monitors, Open-Meteo / Copernicus CAMS forecasts, NASA FIRMS, and NDMA SACHET.
          </p>
        </div>
        <div>
          <p className="text-sm font-semibold text-text-primary">20,127 borewell stations</p>
          <p className="mt-1 text-xs leading-relaxed text-text-secondary">
            CGWB groundwater history evaluated against BIS IS 10500:2012 limits with transparent sample dates.
          </p>
        </div>
        <div>
          <p className="text-sm font-semibold text-text-primary">Honest about gaps</p>
          <p className="mt-1 text-xs leading-relaxed text-text-secondary">
            Clearly separates observed readings, regional estimates, and untested parameters—never fabricating missing values.
          </p>
        </div>
      </section>
    </div>
  );
}
