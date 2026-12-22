"use client";

import { useEffect, useRef, useState } from "react";
import { Mic, MicOff, Send } from "lucide-react";

type Recognition = {
  lang: string;
  start(): void;
  abort(): void;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
};

type SpeechWindow = {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
};

export function ChatInput({
  value,
  onChange,
  onSend,
  isStreaming,
}: {
  value: string;
  onChange: (text: string) => void;
  onSend: (text: string) => void;
  isStreaming?: boolean;
}) {
  const recognition = useRef<Recognition | null>(null);
  const [listening, setListening] = useState(false);
  const [status, setStatus] = useState("");

  useEffect(
    () => () => {
      if (!recognition.current) return;
      recognition.current.onend = recognition.current.onerror = recognition.current.onresult = null;
      recognition.current.abort();
    },
    [],
  );

  function toggleMic() {
    setStatus("");
    if (recognition.current) {
      recognition.current.abort();
      recognition.current = null;
      setListening(false);
      return;
    }
    const browser = window as unknown as SpeechWindow;
    const Speech = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
    if (!Speech) {
      setStatus("Voice input is unavailable in this browser. You can still type.");
      return;
    }
    try {
      const input = new Speech();
      input.lang = "en-IN";
      recognition.current = input;
      input.onend = () => {
        if (recognition.current === input) {
          recognition.current = null;
          setListening(false);
        }
      };
      input.onresult = (event) => {
        if (recognition.current === input) onChange(event.results[0]?.[0]?.transcript ?? "");
      };
      input.onerror = () => {
        if (recognition.current === input) {
          recognition.current = null;
          setListening(false);
          setStatus("Microphone access was denied or unavailable. You can still type.");
        }
      };
      input.start();
      setListening(true);
    } catch {
      recognition.current = null;
      setListening(false);
      setStatus("Microphone access was unavailable. You can still type.");
    }
  }

  function send() {
    if (value.trim() && !isStreaming) onSend(value.trim());
  }

  return (
    <form
      className="space-y-3 rounded-card border border-border-default bg-bg-card p-4 shadow-card"
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
    >
      <label htmlFor="chat-question" className="block text-xs font-medium uppercase tracking-wider text-text-muted">
        Your question
      </label>
      <textarea
        id="chat-question"
        rows={3}
        value={value}
        placeholder="Ask about current AQI, safe outdoor times, weather precautions, or groundwater quality…"
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && !isStreaming) {
            event.preventDefault();
            send();
          }
        }}
        className="w-full resize-y rounded-xl border border-border-default bg-bg-secondary/60 p-3 text-sm text-text-primary placeholder-text-muted outline-none transition-colors focus:border-accent-primary/70"
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-2">
          <button type="submit" className="btn-primary" disabled={!value.trim() || isStreaming}>
            <Send size={14} aria-hidden="true" />
            Send question
          </button>
          <button
            type="button"
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-3.5 py-2 text-xs font-medium transition-colors ${
              listening
                ? "border-danger/50 bg-danger/10 text-danger"
                : "border-border-default bg-bg-secondary text-text-secondary hover:border-border-light hover:text-text-primary"
            }`}
            onClick={toggleMic}
          >
            {listening ? <MicOff size={14} aria-hidden="true" /> : <Mic size={14} aria-hidden="true" />}
            {listening ? "Stop microphone" : "Use microphone"}
          </button>
        </div>
        <span className="hidden text-xs text-text-muted sm:inline">Enter to send · Shift+Enter for new line</span>
      </div>
      {status && (
        <p role="status" className="text-xs text-text-secondary">
          {status}
        </p>
      )}
    </form>
  );
}
