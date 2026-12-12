import { useCallback, useEffect, useRef, useState } from "react";

export interface StreamOptions {
  city: string;
  profile: string;
  memory: StreamMemoryItem[];
  onChunk?: (text: string) => void;
  onMetadata?: (meta: unknown) => void;
  onSuggestions?: (suggestions: string[]) => void;
  onDone?: (finalText: string) => void;
  onReset?: () => void;
  onInterrupted?: (message: string) => void;
}

export interface MemoryItem {
  type: "city" | "profile" | "topic" | "preference";
  value: string;
  addedAt: Date;
}

export interface SerializedMemoryItem {
  type: "city" | "profile" | "topic" | "preference";
  value: string;
  addedAt: string;
}

export interface StreamMemoryItem {
  type: "city" | "profile" | "topic" | "preference";
  value: string;
  addedAt: string | Date;
}

export interface StreamState {
  isStreaming: boolean;
  currentText: string;
  pendingCards: string[];
  pendingSuggestions: string[];
  error: string | null;
}

interface StreamFrame {
  type: "chunk" | "reset" | "metadata" | "cards" | "suggestions" | "done" | "error";
  text?: string;
  message?: string;
  cards?: string[];
  suggestions?: string[];
  [key: string]: unknown;
}

function parseSseBlock(block: string): StreamFrame | null {
  let eventType = "message";
  const data: string[] = [];

  for (const line of block.split(/\r?\n/)) {
    if (line.startsWith(":")) continue;
    if (line.startsWith("event:")) {
      eventType = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      data.push(line.slice(5).trimStart());
    }
  }

  if (data.length === 0) return null;
  const parsed = JSON.parse(data.join("\n")) as Partial<StreamFrame>;
  return {
    ...parsed,
    type: parsed.type || (eventType as StreamFrame["type"]),
  } as StreamFrame;
}

export const useStreamingChat = () => {
  const abortControllerRef = useRef<AbortController | null>(null);
  useEffect(() => () => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
  }, []);
  const [streamState, setStreamState] = useState<StreamState>({
    isStreaming: false,
    currentText: "",
    pendingCards: [],
    pendingSuggestions: [],
    error: null,
  });

  const apiBaseUrl =
    process.env.NEXT_PUBLIC_API_BASE_URL ||
    process.env.NEXT_PUBLIC_API_URL ||
    "http://127.0.0.1:8000";

  const streamMessage = useCallback(
    async (query: string, options: StreamOptions) => {
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;
      setStreamState({
        isStreaming: true,
        currentText: "",
        pendingCards: [],
        pendingSuggestions: [],
        error: null,
      });

      let accumulatedText = "";
      let completed = false;
      let reader: ReadableStreamDefaultReader<Uint8Array> | null = null;

      const handleFrame = (frame: StreamFrame) => {
        if (controller.signal.aborted) return;
        if (frame.type === "chunk") {
          const text = frame.text || "";
          accumulatedText += text;
          setStreamState((previous) => ({
            ...previous,
            currentText: accumulatedText,
          }));
          options.onChunk?.(text);
        } else if (frame.type === "reset") {
          accumulatedText = "";
          options.onReset?.();
          setStreamState((previous) => ({ ...previous, currentText: "" }));
        } else if (frame.type === "metadata") {
          options.onMetadata?.(frame);
        } else if (frame.type === "cards") {
          setStreamState((previous) => ({
            ...previous,
            pendingCards: Array.isArray(frame.cards) ? frame.cards : [],
          }));
        } else if (frame.type === "suggestions") {
          const suggestions = Array.isArray(frame.suggestions) ? frame.suggestions : [];
          setStreamState((previous) => ({
            ...previous,
            pendingSuggestions: suggestions,
          }));
          options.onSuggestions?.(suggestions);
        } else if (frame.type === "error") {
          throw new Error(frame.message || "The chat stream failed.");
        } else if (frame.type === "done") {
          completed = true;
        }
      };

      try {
        const response = await fetch(
          `${apiBaseUrl.replace(/\/$/, "")}/api/chat/stream`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              query,
              city: options.city,
              profile: options.profile,
              memory: options.memory.map((item) => ({
                ...item,
                addedAt:
                  typeof item.addedAt === "string"
                    ? item.addedAt
                    : item.addedAt.toISOString(),
              })),
            }),
            signal: controller.signal,
          }
        );

        if (!response.ok) {
          throw new Error(`Unable to start chat stream (${response.status}).`);
        }
        if (!response.body) {
          throw new Error("The browser does not support streaming responses.");
        }

        reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (!completed) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          let boundary = buffer.search(/\r?\n\r?\n/);
          while (boundary !== -1) {
            const separator = buffer.slice(boundary).match(/^\r?\n\r?\n/)?.[0] || "\n\n";
            const block = buffer.slice(0, boundary);
            buffer = buffer.slice(boundary + separator.length);
            const frame = parseSseBlock(block);
            if (frame) handleFrame(frame);
            if (completed) break;
            boundary = buffer.search(/\r?\n\r?\n/);
          }
        }

        buffer += decoder.decode();
        if (!completed && buffer.trim()) {
          const frame = parseSseBlock(buffer);
          if (frame) handleFrame(frame);
        }
        if (!completed) {
          throw new Error("The chat stream ended before completion.");
        }
        if (!controller.signal.aborted) options.onDone?.(accumulatedText);
      } catch (error) {
        if (!controller.signal.aborted) {
          const message = error instanceof Error ? error.message : "The chat stream failed.";
          setStreamState((previous) => ({ ...previous, error: message }));
          options.onInterrupted?.(message);
        }
      } finally {
        if (reader) {
          try {
            await reader.cancel();
          } catch {
            // The stream may already be closed.
          }
          reader.releaseLock();
        }
        if (abortControllerRef.current === controller) {
          abortControllerRef.current = null;
          setStreamState((previous) => ({ ...previous, isStreaming: false }));
        }
      }
    },
    [apiBaseUrl]
  );

  const cancelStream = useCallback(() => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    setStreamState((previous) => ({ ...previous, isStreaming: false }));
  }, []);

  return {
    streamMessage,
    cancelStream,
    ...streamState,
  };
};
