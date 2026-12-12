"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Droplets, Map, TriangleAlert } from "lucide-react";
import { SearchBar } from "@/components/ui/SearchBar";

const cities = ["Delhi", "Mumbai", "Bengaluru", "Chennai", "Hyderabad", "Kolkata"];

const destinations = [
  { href: "/water", label: "Water quality", detail: "Find historical station readings.", Icon: Droplets },
  { href: "/map", label: "Hazard map", detail: "Explore conditions and available detections by city.", Icon: Map },
  { href: "/alerts", label: "Alerts", detail: "See available official bulletins and local condition flags.", Icon: TriangleAlert },
];

export default function HomePage() {
  const router = useRouter();
  const dashboard = (city: string) => `/dashboard?city=${encodeURIComponent(city)}`;

  return (
    <div className="mx-auto w-full max-w-6xl px-4 py-16 sm:px-8 sm:py-24">
      <section className="max-w-3xl">
        <h1 className="text-balance text-4xl font-semibold tracking-tight text-text-primary sm:text-6xl">
          Check conditions in your city
        </h1>
        <p className="mt-5 max-w-xl text-base leading-7 text-text-secondary sm:text-lg">
          Look up current air quality and weather, then check the outdoor forecast before you go.
        </p>
        <div className="mt-8 max-w-xl">
          <label htmlFor="home-city" className="mb-2 block text-sm font-medium text-text-primary">City name</label>
          <SearchBar inputId="home-city" onSearch={(city) => router.push(dashboard(city))} placeholder="Search for an Indian city" />
        </div>
        <div className="mt-4 flex flex-wrap gap-2" aria-label="Popular cities">
          {cities.map((city) => (
            <Link key={city} href={dashboard(city)} prefetch={false}
              className="rounded-lg border border-border-default px-3 py-2 text-sm text-text-secondary hover:border-accent-primary hover:text-text-primary">
              {city}
            </Link>
          ))}
        </div>
      </section>
      <nav aria-label="Explore LifeCheck AI" className="mt-14 grid gap-3 sm:grid-cols-3">
        {destinations.map(({ href, label, detail, Icon }) => (
          <Link href={href} key={href} className="group flex gap-3 rounded-xl border border-border-default bg-bg-card p-4 hover:border-accent-primary">
            <Icon aria-hidden="true" className="mt-0.5 shrink-0 text-accent-primary" size={19} />
            <span className="grow">
              <span className="block font-semibold text-text-primary">{label}</span>
              <span className="mt-1 block text-sm leading-5 text-text-secondary">{detail}</span>
            </span>
            <ArrowRight aria-hidden="true" className="mt-0.5 shrink-0 text-text-muted group-hover:text-accent-primary" size={17} />
          </Link>
        ))}
      </nav>
    </div>
  );
}
