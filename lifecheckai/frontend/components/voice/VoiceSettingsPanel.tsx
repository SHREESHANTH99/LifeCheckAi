"use client";

import React, { useState } from "react";
import { useVoiceSettings } from "@/app/context/VoiceContext";
import { Volume2, Mic2, Volume, ChevronDown, ChevronUp } from "lucide-react";

interface VoiceSettingsPanelProps {
  embedded?: boolean;
}

export const VoiceSettingsPanel: React.FC<VoiceSettingsPanelProps> = ({ embedded = false }) => {
  const { settings, setProactiveAlertsEnabled, setChatVoiceModeEnabled } = useVoiceSettings();
  const [isExpanded, setIsExpanded] = useState(false);

  return (
    <div className={embedded ? "w-full" : "card !p-0 overflow-hidden"}>
      <button
        type="button"
        aria-expanded={isExpanded}
        onClick={() => setIsExpanded(!isExpanded)}
        className="flex w-full cursor-pointer items-center justify-between text-left transition-colors"
      >
        <span className="flex items-center gap-2.5 text-sm font-medium text-text-primary">
          <Volume2 size={16} className="text-accent-primary" aria-hidden="true" />
          Voice settings
        </span>
        <span className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-border-default bg-bg-secondary px-3 text-xs font-medium text-text-secondary hover:border-border-light hover:text-text-primary">
          {isExpanded ? "Close" : "Configure"}
          {isExpanded ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
        </span>
      </button>

      {isExpanded && (
        <div className="mt-4 space-y-3 border-t border-border-default pt-4">
          <div className="flex items-center justify-between gap-4 rounded-xl border border-border-default bg-bg-secondary/50 p-3.5">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-accent-primary/10 p-2 text-accent-primary">
                <Mic2 size={15} aria-hidden="true" />
              </div>
              <div>
                <h4 className="text-sm font-medium text-text-primary">Proactive voice alerts</h4>
                <p className="mt-0.5 text-xs text-text-secondary">
                  Announce alerts automatically when conditions worsen
                </p>
              </div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={settings.proactiveAlertsEnabled}
              aria-label="Toggle proactive voice alerts"
              onClick={() => setProactiveAlertsEnabled(!settings.proactiveAlertsEnabled)}
              className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border transition-colors ${
                settings.proactiveAlertsEnabled
                  ? "border-accent-primary bg-accent-primary"
                  : "border-border-light bg-border-default"
              }`}
            >
              <span
                className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
                  settings.proactiveAlertsEnabled ? "translate-x-5" : "translate-x-1"
                }`}
              />
            </button>
          </div>

          <div className="flex items-center justify-between gap-4 rounded-xl border border-border-default bg-bg-secondary/50 p-3.5">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-accent-primary/10 p-2 text-accent-primary">
                <Volume size={15} aria-hidden="true" />
              </div>
              <div>
                <h4 className="text-sm font-medium text-text-primary">Chat voice mode</h4>
                <p className="mt-0.5 text-xs text-text-secondary">
                  Read assistant replies aloud and support voice input
                </p>
              </div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={settings.chatVoiceModeEnabled}
              aria-label="Toggle chat voice mode"
              onClick={() => setChatVoiceModeEnabled(!settings.chatVoiceModeEnabled)}
              className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border transition-colors ${
                settings.chatVoiceModeEnabled
                  ? "border-accent-primary bg-accent-primary"
                  : "border-border-light bg-border-default"
              }`}
            >
              <span
                className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
                  settings.chatVoiceModeEnabled ? "translate-x-5" : "translate-x-1"
                }`}
              />
            </button>
          </div>

          <p className="text-xs leading-relaxed text-text-muted">
            Uses built-in browser speech by default so audio works with zero setup; optional remote voice activates automatically when enabled.
          </p>
        </div>
      )}
    </div>
  );
};
