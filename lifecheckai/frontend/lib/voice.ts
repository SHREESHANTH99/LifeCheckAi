import { API_BASE } from "@/lib/api/client";


export interface SpeakOptions {
  onStart?: () => void;
  onEnd?: () => void;
  onError?: (error: Error) => void;
  rate?: number;
  pitch?: number;
  volume?: number;
}

export interface AudioAnalyzerState {
  isPlaying: boolean;
  frequency: Uint8Array;
  dataArray: Uint8Array;
}

interface BriefingData {
  city: string;
  overall?: { verdict?: string; summary?: string };
  air_quality?: { aqi?: number | null; level?: string; advice?: string; aqi_basis?: string | null };
  weather?: { temp_celsius?: number; condition?: string; advice?: string };
  pollen?: { level?: string; advice?: string };
  cache_hit?: boolean;
  missing_signals?: string[];
}

let currentAudio: HTMLAudioElement | null = null;
let currentSpeech: SpeechSynthesisUtterance | null = null;
let currentRequest: AbortController | null = null;
let cancelPlayback: (() => void) | null = null;

function stopSpeaking(): void {
  currentRequest?.abort();
  currentRequest = null;
  cancelPlayback?.();
  cancelPlayback = null;
  if (currentAudio) {
    currentAudio.pause();
    currentAudio.currentTime = 0;
    currentAudio = null;
  }
  currentSpeech = null;
  if (typeof window !== "undefined" && "speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
}

async function playAudioBlob(blob: Blob, options: SpeakOptions): Promise<void> {
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  currentAudio = audio;

  await new Promise<void>((resolve, reject) => {
    const finish = (error?: Error) => {
      URL.revokeObjectURL(url);
      if (currentAudio === audio) {
        currentAudio = null;
        cancelPlayback = null;
      }
      if (error) reject(error);
      else resolve();
    };
    cancelPlayback = () => { audio.pause(); finish(); };
    audio.onplaying = () => options.onStart?.();
    audio.onended = () => {
      options.onEnd?.();
      finish();
    };
    audio.onerror = () => {
      finish(new Error("Audio playback failed."));
    };
    audio.play().catch((error: unknown) => {
      finish(error instanceof Error ? error : new Error("Audio playback failed."));
    });
  });
}

function speakWithBrowserFallback(text: string, options: SpeakOptions): Promise<void> {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) {
    throw new Error("Browser speech synthesis is unavailable.");
  }

  return new Promise<void>((resolve, reject) => {
    const utterance = new SpeechSynthesisUtterance(text);
    currentSpeech = utterance;
    utterance.rate = options.rate ?? 1;
    utterance.pitch = options.pitch ?? 1;
    utterance.volume = options.volume ?? 1;

    const voices = window.speechSynthesis.getVoices();
    const voice =
      voices.find((candidate) => candidate.localService && /^en-IN$/i.test(candidate.lang)) ||
      voices.find((candidate) => candidate.localService && /^en/i.test(candidate.lang)) ||
      voices.find((candidate) => /en/i.test(candidate.lang)) ||
      voices[0];
    if (voice) utterance.voice = voice;

    utterance.onstart = () => options.onStart?.();
    utterance.onend = () => {
      if (currentSpeech === utterance) {
        currentSpeech = null;
        cancelPlayback = null;
      }
      options.onEnd?.();
      resolve();
    };
    utterance.onerror = () => {
      if (currentSpeech === utterance) {
        currentSpeech = null;
        cancelPlayback = null;
      }
      reject(new Error("Browser speech synthesis failed."));
    };

    window.speechSynthesis.cancel();
    cancelPlayback = () => {
      utterance.onend = utterance.onerror = null;
      window.speechSynthesis.cancel();
      resolve();
    };
    window.speechSynthesis.speak(utterance);
  });
}

function splitSpeechText(text: string, maxLength: number): string[] {
  const chunks: string[] = [];
  let remainder = text.trim();
  while (remainder.length > maxLength) {
    let splitAt = remainder.lastIndexOf(" ", maxLength);
    if (splitAt < maxLength / 2) splitAt = maxLength;
    chunks.push(remainder.slice(0, splitAt).trim());
    remainder = remainder.slice(splitAt).trim();
  }
  if (remainder) chunks.push(remainder);
  return chunks;
}

export async function speakText(text: string, options: SpeakOptions = {}): Promise<void> {
  if (typeof window === "undefined" || !text.trim()) return;

  stopSpeaking();
  const request = new AbortController();
  currentRequest = request;
  if (process.env.NEXT_PUBLIC_ENABLE_REMOTE_VOICE !== "1" && "speechSynthesis" in window) {
    try {
      await speakWithBrowserFallback(text, options);
      return;
    } catch {
      if (request.signal.aborted) return;
    }
  }
  const chunks = splitSpeechText(text, 600);
  for (let index = 0; index < chunks.length; index += 1) {
    if (request.signal.aborted) return;
    try {
      const response = await fetch(`${API_BASE.replace(/\/$/, "")}/api/voice/speak`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: chunks[index] }),
        signal: AbortSignal.any([request.signal, AbortSignal.timeout(8000)]),
      });
      if (!response.ok) {
        throw new Error(`Speech service returned ${response.status}.`);
      }
      const blob = await response.blob();
      if (request.signal.aborted) return;
      await playAudioBlob(blob, {
        ...options,
        onStart: index === 0 ? options.onStart : undefined,
        onEnd: index === chunks.length - 1 ? options.onEnd : undefined,
      });
    } catch {
      if (request.signal.aborted) return;
      try {
        await speakWithBrowserFallback(chunks.slice(index).join(" "), {
          ...options,
          onStart: index === 0 ? options.onStart : undefined,
        });
      } catch (error) {
        const voiceError = error instanceof Error ? error : new Error("Speech playback failed.");
        options.onError?.(voiceError);
        throw voiceError;
      }
      return;
    }
  }
}

function getDayPart(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "morning";
  if (hour < 18) return "afternoon";
  return "evening";
}

export async function speakSafetyBriefing(
  data: BriefingData,
  options: SpeakOptions = {}
): Promise<void> {
  const air = data.air_quality;
  const weather = data.weather;
  const basis = air?.aqi_basis === "ind_cpcb" ? "CPCB National AQI"
    : air?.aqi_basis === "particulate_estimate" ? "Particulate-based AQI estimate" : "Reported AQI";
  const text = [
    `Good ${getDayPart()}. This is your LifeCheck safety briefing for ${data.city}.`,
    data.cache_hit ? "This is a cached snapshot." : "",
    data.overall?.summary || "Outdoor assessment unavailable.",
    air?.aqi == null ? "Air quality is unavailable." : `${basis}: ${air.aqi}. ${air.level || ""}. ${air.advice || ""}`,
    weather?.temp_celsius == null ? "Temperature is unavailable." : `Temperature is ${weather.temp_celsius} degrees Celsius. ${weather.advice || ""}`,
    data.pollen?.advice || "Pollen forecast unavailable.",
    data.missing_signals?.length ? `Missing readings: ${data.missing_signals.join(", ")}.` : "",
  ].filter(Boolean).join(" ");
  await speakText(text, options);
}

export { stopSpeaking };
