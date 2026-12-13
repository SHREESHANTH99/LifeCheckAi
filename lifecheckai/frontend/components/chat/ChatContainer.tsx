"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useSafetyCityQuery } from "@/hooks/queries/useSafetyQuery";
import { useStreamingChat } from "@/hooks/useStreamingChat";
import { ChatInput } from "./ChatInput";
import { createBrowserUuid } from "@/lib/browser-uuid";
import { speakText, stopSpeaking } from "@/lib/voice";

type Reply = {
  id: string; question: string; text: string; sources: string[];
  status: "streaming" | "complete" | "interrupted";
  note?: string;
};

export function ChatContainer({ initialCity = "Delhi" }: { initialCity?: string }) {
  const router = useRouter();
  const [draft, setDraft] = useState("");
  const [locationDraft, setLocationDraft] = useState(initialCity);
  const [replies, setReplies] = useState<Reply[]>([]);
  const [audioStatus, setAudioStatus] = useState("");
  const active = useRef<string | null>(null);
  const safety = useSafetyCityQuery(initialCity);
  const city = safety.data?.city ?? initialCity;
  const chat = useStreamingChat();

  useEffect(() => () => { stopSpeaking(); }, []);

  function update(id: string, patch: Partial<Reply> | ((reply: Reply) => Partial<Reply>)) {
    setReplies(previous => previous.map(reply => reply.id === id
      ? { ...reply, ...(typeof patch === "function" ? patch(reply) : patch) } : reply));
  }

  function send(question: string, retryId?: string) {
    if (!question.trim() || active.current) return;
    const id = retryId ?? createBrowserUuid();
    active.current = id;
    const next: Reply = { id, question, text: "", status: "streaming", sources: [] };
    setReplies(previous => retryId ? previous.map(reply => reply.id === id ? next : reply) : [...previous, next]);
    setDraft("");
    void chat.streamMessage(question, {
      city, profile: "general", memory: [],
      onChunk: text => update(id, reply => ({ text: reply.text + text })),
      onReset: () => update(id, { text: "", sources: [] }),
      onMetadata: value => {
        const raw = value && typeof value === "object" && "sources" in value ? value.sources : null;
        if (Array.isArray(raw)) update(id, { sources: [...new Set(raw.filter((source): source is string => typeof source === "string"))] });
      },
      onDone: text => {
        active.current = null;
        update(id, { text, status: "complete" });
      },
      onInterrupted: note => {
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

  return (
    <div className="mx-auto max-w-3xl space-y-5 px-4 py-6 sm:px-8 sm:py-9">
      <header className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight">Ask about conditions</h1>
        <p className="text-sm text-text-secondary">Location · {city}
          {safety.isError ? " · Conditions could not be verified" : ""}
        </p>
        <Link className="text-sm text-accent-primary underline" href={`/dashboard?city=${encodeURIComponent(city)}`}>View conditions in {city}</Link>
        <form className="flex flex-wrap items-end gap-2" onSubmit={event => {
          event.preventDefault();
          if (locationDraft.trim()) router.push(`/chat?city=${encodeURIComponent(locationDraft.trim())}`);
        }}>
          <label className="min-w-0 text-sm">Change city
            <input value={locationDraft} onChange={event => setLocationDraft(event.target.value)}
              className="mt-1 block max-w-full rounded-lg border border-border-default bg-bg-card p-2" />
          </label>
          <button type="submit" className="rounded-lg border border-border-default px-3 py-2 text-sm">Set city</button>
        </form>
      </header>
      <div aria-label="Conversation" className="divide-y divide-border-default">
        {replies.map(reply => <article key={reply.id} className="space-y-3 py-4">
          <p className="whitespace-pre-wrap break-words font-semibold">{reply.question}</p>
          {reply.text && <p className="whitespace-pre-wrap break-words leading-relaxed text-text-secondary">{reply.text}</p>}
          {reply.status === "streaming" && <p role="status" className="text-sm text-text-secondary">{reply.text ? "Answer in progress" : "Preparing answer…"}</p>}
          {reply.status === "interrupted" && <p role="status" className="text-sm text-warning">{reply.note} {reply.text && "The answer is incomplete."}</p>}
          {reply.sources.length > 0 && <ul aria-label="Response sources" className="flex flex-wrap gap-2">
            {reply.sources.map(source => <li key={source} className="rounded-full border border-border-default px-2 py-1 text-xs">{source}</li>)}
          </ul>}
          {reply.status === "interrupted" && <button type="button" disabled={chat.isStreaming} className="text-sm text-accent-primary underline" onClick={() => send(reply.question, reply.id)}>Retry answer</button>}
          {reply.status === "complete" && <button type="button" className="text-sm text-accent-primary underline" onClick={() => {
            setAudioStatus("Preparing audio…");
            void speakText(reply.text).then(() => setAudioStatus("")).catch(() => setAudioStatus("Audio unavailable. The answer is available above."));
          }}>Read answer aloud</button>}
        </article>)}
      </div>
      {chat.isStreaming && <button type="button" className="rounded-lg border border-border-default px-3 py-2 text-sm" onClick={stop}>Stop generation</button>}
      {audioStatus && <p role="status" className="text-sm text-text-secondary">{audioStatus}{" "}
        <button type="button" className="underline" onClick={() => { stopSpeaking(); setAudioStatus(""); }}>Stop audio</button>
      </p>}
      <ChatInput value={draft} onChange={setDraft} onSend={send} isStreaming={chat.isStreaming} />
    </div>
  );
}
