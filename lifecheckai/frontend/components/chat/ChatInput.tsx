"use client";

import { useEffect, useRef, useState } from "react";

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

export function ChatInput({ value, onChange, onSend, isStreaming }: {
  value: string; onChange: (text: string) => void; onSend: (text: string) => void; isStreaming?: boolean;
}) {
  const recognition = useRef<Recognition | null>(null);
  const [listening, setListening] = useState(false);
  const [status, setStatus] = useState("");

  useEffect(() => () => {
    if (!recognition.current) return;
    recognition.current.onend = recognition.current.onerror = recognition.current.onresult = null;
    recognition.current.abort();
  }, []);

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
      input.onresult = event => { if (recognition.current === input) onChange(event.results[0]?.[0]?.transcript ?? ""); };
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

  return <form className="space-y-2" onSubmit={event => { event.preventDefault(); send(); }}>
    <label htmlFor="chat-question" className="text-sm font-medium">Your question</label>
    <textarea id="chat-question" rows={3} value={value} onChange={event => onChange(event.target.value)}
      onKeyDown={event => {
        if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && !isStreaming) {
          event.preventDefault();
          send();
        }
      }}
      className="w-full resize-y rounded-lg border border-border-default bg-bg-card p-3 text-base"
    />
    <div className="flex flex-wrap gap-2">
      <button type="submit" className="btn-primary" disabled={!value.trim() || isStreaming}>Send question</button>
      <button type="button" className="rounded-lg border border-border-default px-3 py-2 text-sm" onClick={toggleMic}>
        {listening ? "Stop microphone" : "Use microphone"}
      </button>
    </div>
    {status && <p role="status" className="text-sm text-text-secondary">{status}</p>}
  </form>;
}
