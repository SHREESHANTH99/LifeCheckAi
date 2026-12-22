"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Check, Copy, MapPin, MessageSquare, RotateCcw, Square, Volume2 } from "lucide-react";
import { useSafetyCityQuery } from "@/hooks/queries/useSafetyQuery";
import { useStreamingChat } from "@/hooks/useStreamingChat";
import { ChatInput } from "./ChatInput";
import { createBrowserUuid } from "@/lib/browser-uuid";
import { speakText, stopSpeaking } from "@/lib/voice";

type Reply = {
  id: string;
  question: string;
  text: string;
  sources: string[];
  status: "streaming" | "complete" | "interrupted";
  note?: string;
};

export function ChatContainer({ initialCity = "Delhi" }: { initialCity?: string }) {
  const router = useRouter();
  const [draft, setDraft] = useState("");
  const [locationDraft, setLocationDraft] = useState(initialCity);
  const [replies, setReplies] = useState<Reply[]>([]);
  const [audioStatus, setAudioStatus] = useState("");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const active = useRef<string | null>(null);
  const safety = useSafetyCityQuery(initialCity);
  const city = safety.data?.city ?? initialCity;
  const chat = useStreamingChat();

  useEffect(() => () => { stopSpeaking(); }, []);

  const starterQuestions = [
    `What is the current AQI in ${city}?`,
    `Is it safe to exercise outdoors in ${city} today?`,
    `What is the temperature in ${city}?`,
    `How is the groundwater quality in ${city}?`,
  ];

  function update(id: string, patch: Partial<Reply> | ((reply: Reply) => Partial<Reply>)) {
    setReplies((previous) =>
      previous.map((reply) => (reply.id === id ? { ...reply, ...(typeof patch === "function" ? patch(reply) : patch) } : reply)),
    );
  }

  function send(question: string, retryId?: string) {
    if (!question.trim() || active.current) return;
    const id = retryId ?? createBrowserUuid();
    active.current = id;
    const next: Reply = { id, question, text: "", status: "streaming", sources: [] };
    setReplies((previous) => (retryId ? previous.map((reply) => (reply.id === id ? next : reply)) : [...previous, next]));
    setDraft("");
    void chat.streamMessage(question, {
      city,
      profile: "general",
      memory: [],
      onChunk: (text) => update(id, (reply) => ({ text: reply.text + text })),
      onReset: () => update(id, { text: "", sources: [] }),
      onMetadata: (value) => {
        const raw = value && typeof value === "object" && "sources" in value ? value.sources : null;
        if (Array.isArray(raw))
          update(id, { sources: [...new Set(raw.filter((source): source is string => typeof source === "string"))] });
      },
      onDone: (text) => {
        active.current = null;
        update(id, { text, status: "complete" });
      },
      onInterrupted: (note) => {
        active.current = null;
        update(id, { note, status: "interrupted" });
      },
    });
  }

  function stop() {
    if (active.current) update(active.current, { status: "interrupted", note: "Generation stopped." });
    active.current = null;
    chat.cancelStream();
  }

  function copyAnswer(id: string, text: string) {
    void navigator.clipboard?.writeText(text).then(() => {
      setCopiedId(id);
      setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 2000);
    });
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6 px-4 py-6 sm:px-8 sm:py-9">
      <header className="space-y-4 rounded-card border border-border-default bg-bg-card p-5 shadow-card sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="inline-flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-accent-primary">
              <MessageSquare size={14} aria-hidden="true" />
              Grounded Safety Assistant
            </p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-text-primary sm:text-3xl">
              Ask about conditions
            </h1>
            <p className="mt-1 text-sm text-text-secondary">
              Answers stay grounded in live city readings, forecasts, and historical CPCB groundwater data.
            </p>
          </div>
          <Link
            className="shrink-0 rounded-lg border border-border-default bg-bg-secondary px-3 py-1.5 text-xs font-medium text-accent-primary transition-colors hover:border-accent-primary/50"
            href={`/dashboard?city=${encodeURIComponent(city)}`}
          >
            View conditions in {city}
          </Link>
        </div>

        <div className="flex flex-col gap-3 border-t border-border-default pt-4 sm:flex-row sm:items-end sm:justify-between">
          <form
            className="flex flex-wrap items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (locationDraft.trim()) router.push(`/chat?city=${encodeURIComponent(locationDraft.trim())}`);
            }}
          >
            <label className="min-w-0 text-xs font-medium text-text-secondary">
              Change city
              <input
                value={locationDraft}
                onChange={(event) => setLocationDraft(event.target.value)}
                className="mt-1 block w-48 max-w-full rounded-lg border border-border-default bg-bg-secondary px-3 py-2 text-sm text-text-primary outline-none focus:border-accent-primary/70"
              />
            </label>
            <button
              type="submit"
              className="h-[38px] cursor-pointer rounded-lg border border-border-default bg-bg-secondary px-3.5 text-xs font-medium text-text-primary transition-colors hover:border-border-light hover:bg-bg-card-hover"
            >
              Set city
            </button>
          </form>

          <div className="flex flex-wrap items-center gap-2 text-xs text-text-secondary">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-border-default bg-bg-secondary px-3 py-1">
              <MapPin size={12} className="text-accent-primary" aria-hidden="true" />
              <span className="font-medium text-text-primary">{city}</span>
              {safety.data?.air_quality?.aqi != null ? ` · AQI ${safety.data.air_quality.aqi}` : ""}
              {safety.data?.weather?.temp_celsius != null ? ` · ${safety.data.weather.temp_celsius} °C` : ""}
              {safety.isError ? " · Unverified" : ""}
            </span>
            {safety.data?.overall?.verdict && safety.data.overall.verdict !== "UNKNOWN" && (
              <span
                className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${
                  safety.data.overall.verdict === "SAFE"
                    ? "border-safe/35 bg-safe/10 text-safe"
                    : safety.data.overall.verdict === "CAUTION"
                    ? "border-warning/35 bg-warning/10 text-warning"
                    : "border-danger/35 bg-danger/10 text-danger"
                }`}
              >
                {safety.data.overall.verdict === "SAFE"
                  ? "Safe outdoors"
                  : safety.data.overall.verdict === "CAUTION"
                  ? "Caution outdoors"
                  : "Elevated risk"}
              </span>
            )}
          </div>
        </div>
      </header>

      {replies.length === 0 && (
        <section aria-label="Suggested questions" className="space-y-2.5">
          <p className="text-xs font-medium uppercase tracking-wider text-text-muted">Suggested questions</p>
          <div className="grid gap-2 sm:grid-cols-2">
            {starterQuestions.map((question) => (
              <button
                key={question}
                type="button"
                onClick={() => send(question)}
                className="cursor-pointer rounded-xl border border-border-default bg-bg-card p-3.5 text-left text-sm text-text-secondary transition-colors hover:border-accent-primary/50 hover:bg-bg-card-hover hover:text-text-primary"
              >
                {question}
              </button>
            ))}
          </div>
        </section>
      )}

      {replies.length > 0 && (
        <div aria-label="Conversation" className="space-y-4">
          {replies.map((reply) => (
            <article key={reply.id} className="space-y-3">
              <div className="flex justify-end">
                <p className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-tr-sm bg-accent-primary/15 border border-accent-primary/35 px-4 py-2.5 text-sm font-medium text-text-primary">
                  {reply.question}
                </p>
              </div>

              <div className="space-y-3 rounded-card border border-border-default bg-bg-card p-5 shadow-card">
                {reply.text && (
                  <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-text-primary">{reply.text}</p>
                )}
                {reply.status === "streaming" && (
                  <p role="status" className="text-xs text-text-secondary">
                    {reply.text ? "Answer in progress…" : "Checking live readings…"}
                  </p>
                )}
                {reply.status === "interrupted" && (
                  <p role="status" className="text-xs text-warning">
                    {reply.note} {reply.text && "The answer is incomplete."}
                  </p>
                )}

                {reply.sources.length > 0 && (
                  <ul aria-label="Response sources" className="flex flex-wrap gap-1.5 pt-1">
                    {reply.sources.map((source) => (
                      <li
                        key={source}
                        className="rounded-full border border-border-default bg-bg-secondary px-2.5 py-0.5 text-[11px] text-text-secondary"
                      >
                        {source}
                      </li>
                    ))}
                  </ul>
                )}

                {(reply.status === "complete" || reply.status === "interrupted") && (
                  <div className="flex flex-wrap items-center gap-3 border-t border-border-default pt-3 text-xs">
                    {reply.status === "complete" && (
                      <>
                        <button
                          type="button"
                          className="inline-flex cursor-pointer items-center gap-1.5 text-text-secondary transition-colors hover:text-text-primary"
                          onClick={() => copyAnswer(reply.id, reply.text)}
                        >
                          {copiedId === reply.id ? <Check size={13} className="text-safe" aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
                          {copiedId === reply.id ? "Copied" : "Copy"}
                        </button>
                        <button
                          type="button"
                          className="inline-flex cursor-pointer items-center gap-1.5 text-accent-primary transition-colors hover:brightness-110"
                          onClick={() => {
                            setAudioStatus("Preparing audio…");
                            void speakText(reply.text)
                              .then(() => setAudioStatus(""))
                              .catch(() => setAudioStatus("Audio unavailable. The answer is available above."));
                          }}
                        >
                          <Volume2 size={13} aria-hidden="true" />
                          Read answer aloud
                        </button>
                      </>
                    )}
                    {reply.status === "interrupted" && (
                      <button
                        type="button"
                        disabled={chat.isStreaming}
                        className="inline-flex cursor-pointer items-center gap-1.5 text-accent-primary underline disabled:opacity-50"
                        onClick={() => send(reply.question, reply.id)}
                      >
                        <RotateCcw size={13} aria-hidden="true" />
                        Retry answer
                      </button>
                    )}
                  </div>
                )}
              </div>
            </article>
          ))}
        </div>
      )}

      {chat.isStreaming && (
        <button
          type="button"
          className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-border-default bg-bg-card px-3.5 py-2 text-xs font-medium text-text-primary transition-colors hover:border-border-light"
          onClick={stop}
        >
          <Square size={12} aria-hidden="true" />
          Stop generation
        </button>
      )}

      {audioStatus && (
        <p role="status" className="text-xs text-text-secondary">
          {audioStatus}{" "}
          <button
            type="button"
            className="font-medium text-accent-primary underline"
            onClick={() => {
              stopSpeaking();
              setAudioStatus("");
            }}
          >
            Stop audio
          </button>
        </p>
      )}

      <ChatInput value={draft} onChange={setDraft} onSend={send} isStreaming={chat.isStreaming} />
    </div>
  );
}
