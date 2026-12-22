import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { speakText, stopSpeaking } from "@/lib/voice";

class MockUtterance {
  text: string;
  rate = 1;
  pitch = 1;
  volume = 1;
  voice: SpeechSynthesisVoice | null = null;
  onstart: (() => void) | null = null;
  onend: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(text: string) {
    this.text = text;
  }
}

describe("voice speech playback and browser fallback", () => {
  const originalRemote = process.env.NEXT_PUBLIC_ENABLE_REMOTE_VOICE;
  let speakSpy: ReturnType<typeof vi.fn>;
  let cancelSpy: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    speakSpy = vi.fn((utterance: MockUtterance) => {
      utterance.onstart?.();
      utterance.onend?.();
    });
    cancelSpy = vi.fn();

    vi.stubGlobal("SpeechSynthesisUtterance", MockUtterance);
    Object.defineProperty(window, "speechSynthesis", {
      configurable: true,
      value: {
        getVoices: () => [{ localService: true, lang: "en-IN", name: "Test EN-IN" }],
        speak: speakSpy,
        cancel: cancelSpy,
      },
    });
  });

  afterEach(() => {
    stopSpeaking();
    process.env.NEXT_PUBLIC_ENABLE_REMOTE_VOICE = originalRemote;
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("uses browser speech synthesis by default without calling remote voice API", async () => {
    delete process.env.NEXT_PUBLIC_ENABLE_REMOTE_VOICE;
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    await speakText("Delhi air quality is moderate.");

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(speakSpy).toHaveBeenCalledTimes(1);
  });

  it("falls back to browser speech synthesis when remote /api/voice/speak returns 503", async () => {
    process.env.NEXT_PUBLIC_ENABLE_REMOTE_VOICE = "1";
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(JSON.stringify({ detail: "Unavailable" }), { status: 503 }));

    await speakText("LifeCheck voice fallback check.");

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(String(fetchSpy.mock.calls[0][0])).toContain("/api/voice/speak");
    expect(speakSpy).toHaveBeenCalledTimes(1);
  });
});
