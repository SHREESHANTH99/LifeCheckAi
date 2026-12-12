import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useStreamingChat } from "@/hooks/useStreamingChat";

afterEach(() => vi.unstubAllGlobals());

it("preserves partial text and reports a dropped stream without completing it", async () => {
  const response = new Response('event: chunk\ndata: {"text":"Partial answer"}\n\n');
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
  const onChunk = vi.fn();
  const onDone = vi.fn();
  const onInterrupted = vi.fn();
  const { result } = renderHook(useStreamingChat);

  await act(async () => {
    await result.current.streamMessage("What are conditions like?", {
      city: "Delhi", profile: "general", memory: [], onChunk, onDone, onInterrupted,
    });
  });

  expect(onChunk).toHaveBeenCalledWith("Partial answer");
  expect(onInterrupted).toHaveBeenCalledWith("The chat stream ended before completion.");
  expect(onDone).not.toHaveBeenCalled();
  expect(result.current.isStreaming).toBe(false);
});
