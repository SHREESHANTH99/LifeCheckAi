"use client";

import { useState } from "react";
import { Dialog } from "@/components/ui/Dialog";
import { showToast } from "@/components/ui/Toast";

const reportTypes = [
  { id: "smoke", label: "Smoke or fire" },
  { id: "flood", label: "Flooding" },
  { id: "dust_storm", label: "Dust storm" },
  { id: "chemical", label: "Chemical smell" },
  { id: "road_block", label: "Road block" },
  { id: "safe_zone", label: "Safe zone" },
] as const;

type ReportType = typeof reportTypes[number]["id"];

interface CrowdReportModalProps {
  lat: number;
  lon: number;
  city: string;
  onSubmit: (report: { city: string; lat: number; lon: number; type: ReportType; description: string }) => Promise<unknown>;
}

export function CrowdReportModal({ lat, lon, city, onSubmit }: CrowdReportModalProps) {
  const [open, setOpen] = useState(false);
  const [type, setType] = useState<ReportType>("smoke");
  const [description, setDescription] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submit() {
    if (submitting) return;
    setSubmitting(true);
    try {
      const saved = await onSubmit({ city, lat, lon, type, description: description.trim() });
      if (!saved) throw new Error("Report unavailable");
      showToast("success", "Community report submitted.");
      setDescription("");
      setOpen(false);
    } catch {
      showToast("error", "Could not submit the report. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  const field = "mt-1 w-full rounded-lg border border-border-default bg-bg-primary p-2";
  return (
    <Dialog open={open} onOpenChange={setOpen} title="Submit a community report"
      description={`Your report will share an approximate location in ${city}.`}
      trigger={<button type="button" className="text-accent-primary underline">Submit a community report</button>}>
      <form className="space-y-3 text-sm" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
        <label className="block">Condition
          <select value={type} onChange={(event) => setType(event.target.value as ReportType)} className={field}>
            {reportTypes.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
        </label>
        <label className="block">Description (optional)
          <textarea value={description} maxLength={120} onChange={(event) => setDescription(event.target.value)}
            rows={3} className={field} />
        </label>
        <button type="submit" disabled={submitting} className="btn-primary">{submitting ? "Submitting…" : "Submit report"}</button>
      </form>
    </Dialog>
  );
}
