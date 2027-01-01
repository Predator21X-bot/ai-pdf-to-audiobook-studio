import type { ReadinessResponse, StudioBook, VoiceInfo } from "@/lib/types";

export async function fetchReadiness(): Promise<ReadinessResponse> {
  const response = await fetch("/api/health/readiness");
  if (!response.ok) {
    throw new Error(`Readiness check failed (${response.status})`);
  }
  return response.json() as Promise<ReadinessResponse>;
}

export async function fetchVoices(): Promise<VoiceInfo[]> {
  const response = await fetch("/api/tts/voices");
  if (!response.ok) {
    throw new Error(`Failed to load voices (${response.status})`);
  }
  return response.json() as Promise<VoiceInfo[]>;
}

export async function analyzePdf(file: File, enableAiRepair: boolean): Promise<StudioBook> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("enable_ai_repair", String(enableAiRepair));

  const response = await fetch("/api/pipeline/analyze", {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    let detail = `Upload failed (${response.status})`;
    try {
      const err = (await response.json()) as { detail?: string };
      if (err.detail) detail = err.detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }

  return response.json() as Promise<StudioBook>;
}

export async function fetchVoicePreview(
  text: string,
  voiceId: string,
  speed: number
): Promise<Blob> {
  const response = await fetch("/api/tts/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, voice_id: voiceId, speed }),
  });

  if (!response.ok) {
    let detail = `Voice preview failed (${response.status})`;
    try {
      const err = (await response.json()) as { detail?: string };
      if (err.detail) detail = err.detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }

  return response.blob();
}

export async function synthesizeChapterStateless(
  chapterTitle: string,
  cleanedText: string,
  voiceId: string,
  speed: number
): Promise<{ blob: Blob; durationMs: number }> {
  const response = await fetch("/api/pipeline/synthesize-chapter", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      chapter_title: chapterTitle,
      cleaned_text: cleanedText,
      voice_id: voiceId,
      speed,
    }),
  });

  if (!response.ok) {
    let detail = `Chapter synthesis failed (${response.status})`;
    try {
      const err = (await response.json()) as { detail?: string };
      if (err.detail) detail = err.detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }

  const durationMs = Number(response.headers.get("X-Duration-Ms") ?? "0") || 0;
  const blob = await response.blob();
  return { blob, durationMs };
}

export async function exportAudiobookStateless(params: {
  bookTitle: string;
  author: string | null;
  format: "MP3_ZIP" | "M4B";
  chapters: Array<{ title: string; durationMs: number; blob: Blob; filename: string }>;
}): Promise<Blob> {
  const form = new FormData();
  form.append("book_title", params.bookTitle);
  form.append("export_format", params.format);
  if (params.author) form.append("author", params.author);

  for (const ch of params.chapters) {
    form.append("chapter_titles", ch.title);
    form.append("durations_ms", String(Math.max(1, ch.durationMs)));
    form.append("files", ch.blob, ch.filename);
  }

  const response = await fetch("/api/pipeline/export-audiobook", {
    method: "POST",
    body: form,
  });

  if (!response.ok) {
    let detail = `Export failed (${response.status})`;
    try {
      const err = (await response.json()) as { detail?: string };
      if (err.detail) detail = err.detail;
    } catch {
      // ignore non-json body
    }
    throw new Error(detail);
  }

  return response.blob();
}
