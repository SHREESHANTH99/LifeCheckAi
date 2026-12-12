"use client";

import { useState } from "react";

interface SubscriptionSettings {
  enabled: boolean;
  cities: string[];
  threshold: number;
}

const STORAGE_KEY = "lifecheck_alert_subscription";
const defaults: SubscriptionSettings = { enabled: false, cities: [], threshold: 200 };

export function AlertSubscription({ onSubscribe }: { onSubscribe?: (settings: SubscriptionSettings) => void }) {
  const [settings, setSettings] = useState(() => {
    try {
      const value = localStorage.getItem(STORAGE_KEY);
      return value ? Object.assign({}, defaults, JSON.parse(value)) as SubscriptionSettings : defaults;
    } catch {
      return defaults;
    }
  });
  const [saved, setSaved] = useState("");
  function save() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
      setSaved("Preferences saved in this browser.");
      onSubscribe?.(settings);
    } catch {
      setSaved("This browser could not save your preferences.");
    }
  }
  return <section className="space-y-2">
    <h3 className="font-semibold">Local alert preferences</h3>
    <p className="text-sm text-text-secondary">Preferences stay in this browser. No notifications are sent.</p>
    <label className="block text-sm">Cities, separated by commas
      <input className="ml-2 rounded border border-border-default bg-bg-card p-2" defaultValue={settings.cities.join(", ")}
        onChange={event => setSettings({ ...settings, cities: event.target.value.split(",").map(value => value.trim()).filter(Boolean) })} />
    </label>
    <button type="button" onClick={save} className="text-sm text-accent-primary underline">Save preferences</button>
    {saved && <p role="status" className="text-sm">{saved}</p>}
  </section>;
}
