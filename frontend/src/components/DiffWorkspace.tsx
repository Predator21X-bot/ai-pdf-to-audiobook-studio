import { useEffect, useMemo, useState } from "react";
import {
  AudioWaveform,
  Columns2,
  Loader2,
  Pencil,
  Play,
  ShieldCheck,
  Sparkles,
  Volume2,
} from "lucide-react";
import { fetchVoicePreview } from "@/lib/api";
import { computeWordDiff } from "@/lib/diff";
import type { StudioChapter, VoiceInfo } from "@/lib/types";
import { cn } from "@/lib/utils";

interface DiffWorkspaceProps {
  chapter: StudioChapter;
  voices: VoiceInfo[];
  selectedVoiceId: string;
  speechRate: number;
  isSynthesizing: boolean;
  batchProgress: { current: number; total: number; chapterTitle: string } | null;
  synthesisError: string | null;
  enabledChapterCount: number;
  onVoiceChange: (voiceId: string) => void;
  onSpeechRateChange: (rate: number) => void;
  onUpdateTitle: (title: string) => void;
  onUpdateCleanedText: (text: string) => void;
  onSynthesizeChapter: () => void;
  onSynthesizeBook: () => void;
  onCancelBatch: () => void;
}

export function DiffWorkspace({
  chapter,
  voices,
  selectedVoiceId,
  speechRate,
  isSynthesizing,
  batchProgress,
  synthesisError,
  enabledChapterCount,
  onVoiceChange,
  onSpeechRateChange,
  onUpdateTitle,
  onUpdateCleanedText,
  onSynthesizeChapter,
  onSynthesizeBook,
  onCancelBatch,
}: DiffWorkspaceProps) {
  const [mode, setMode] = useState<"diff" | "edit">("diff");
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [isPreviewing, setIsPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const handlePreviewVoice = async () => {
    const snippet = chapter.cleaned_text.trim().slice(0, 320);
    if (!snippet) return;
    setIsPreviewing(true);
    setPreviewError(null);
    try {
      const blob = await fetchVoicePreview(snippet, selectedVoiceId, speechRate);
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      setPreviewUrl(URL.createObjectURL(blob));
    } catch (err) {
      setPreviewError(err instanceof Error ? err.message : "Preview unavailable");
    } finally {
      setIsPreviewing(false);
    }
  };

  const diff = useMemo(
    () => computeWordDiff(chapter.raw_text, chapter.cleaned_text),
    [chapter.raw_text, chapter.cleaned_text]
  );

  const report = chapter.cleaning_report;

  return (
    <section className="flex h-full min-h-0 flex-col overflow-hidden bg-zinc-950">
      {/* Chapter Title & Mode Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800/80 px-5 py-3.5">
        <div className="min-w-0 flex-1">
          <input
            type="text"
            value={chapter.title}
            onChange={(e) => onUpdateTitle(e.target.value)}
            className="w-full bg-transparent text-base font-semibold text-zinc-100 outline-none focus:rounded focus:bg-zinc-900 focus:px-2 focus:ring-1 focus:ring-indigo-500/60"
            aria-label="Chapter title"
          />
          <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-zinc-400">
            <span>{chapter.word_count.toLocaleString()} words</span>
            <span>~{Math.max(1, Math.round(chapter.word_count / 155))} min listen</span>
            {chapter.start_page !== null && (
              <span>
                Pages {chapter.start_page}
                {chapter.end_page && ch.endPageDiff(chapter) ? `–${chapter.end_page}` : ""}
              </span>
            )}
          </div>
        </div>

        <div className="flex items-center rounded-lg border border-zinc-800 bg-zinc-900 p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setMode("diff")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition",
              mode === "diff"
                ? "bg-indigo-500 text-white"
                : "text-zinc-400 hover:text-zinc-200"
            )}
          >
            <Columns2 className="h-3.5 w-3.5" />
            Side-by-Side Diff
          </button>
          <button
            type="button"
            onClick={() => setMode("edit")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition",
              mode === "edit"
                ? "bg-indigo-500 text-white"
                : "text-zinc-400 hover:text-zinc-200"
            )}
          >
            <Pencil className="h-3.5 w-3.5" />
            Edit Cleaned Text
          </button>
        </div>
      </div>

      {/* Cleaning & Fidelity Telemetry Bar */}
      <div className="flex flex-wrap items-center gap-4 border-b border-zinc-800/60 bg-zinc-900/40 px-5 py-2 text-xs text-zinc-400">
        <span className="inline-flex items-center gap-1.5 text-emerald-300">
          <ShieldCheck className="h-3.5 w-3.5" />
          Fidelity Guardrail Active
        </span>
        <span>Paragraphs: {report.total_paragraphs}</span>
        <span>Anomalies: {report.anomalous_paragraphs}</span>
        <span className="inline-flex items-center gap-1">
          <Sparkles className="h-3 w-3 text-indigo-400" />
          AI Repaired: {report.llm_repaired_paragraphs}
        </span>
        {report.fidelity_reverts > 0 && (
          <span className="text-rose-300">
            Guardrail Reverts: {report.fidelity_reverts}
          </span>
        )}
        <span className="ml-auto font-mono text-[11px] text-zinc-500">
          {diff.changeCount} token edits
        </span>
      </div>

      {/* Main Content Area: Side-by-Side Diff OR Inline Text Editor */}
      <div className="min-h-0 flex-1 overflow-hidden">
        {mode === "diff" ? (
          <div className="grid h-full min-h-0 grid-cols-1 grid-rows-[minmax(0,1fr)] divide-y divide-zinc-800/80 lg:grid-cols-2 lg:divide-x lg:divide-y-0">
            <div className="flex h-full min-h-0 flex-col overflow-hidden">
              <div className="border-b border-zinc-800/60 bg-zinc-900/30 px-4 py-2 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                Raw Extracted Text
              </div>
              <div className="flex-1 overflow-y-auto p-5 font-mono text-xs leading-6 text-zinc-300 whitespace-pre-wrap">
                {diff.rawSegments.map((seg, i) => (
                  <span
                    key={i}
                    className={
                      seg.type === "removed"
                        ? "rounded bg-rose-500/20 text-rose-200 line-through decoration-rose-400/70"
                        : undefined
                    }
                  >
                    {seg.text}
                  </span>
                ))}
              </div>
            </div>

            <div className="flex h-full min-h-0 flex-col overflow-hidden">
              <div className="border-b border-zinc-800/60 bg-zinc-900/30 px-4 py-2 text-[11px] font-semibold uppercase tracking-wider text-emerald-400">
                Cleaned Narration Text
              </div>
              <div className="flex-1 overflow-y-auto p-5 font-mono text-xs leading-6 text-zinc-100 whitespace-pre-wrap">
                {diff.cleanedSegments.map((seg, i) => (
                  <span
                    key={i}
                    className={
                      seg.type === "added"
                        ? "rounded bg-emerald-500/20 text-emerald-200"
                        : undefined
                    }
                  >
                    {seg.text}
                  </span>
                ))}
              </div>
            </div>
          </div>
        ) : (
          <div className="flex h-full flex-col p-5">
            <textarea
              value={chapter.cleaned_text}
              onChange={(e) => onUpdateCleanedText(e.target.value)}
              className="h-full w-full resize-none rounded-xl border border-zinc-800 bg-zinc-900/60 p-4 font-mono text-xs leading-6 text-zinc-100 outline-none focus:border-indigo-500/60"
              placeholder="Cleaned chapter text ready for TTS..."
            />
          </div>
        )}
      </div>

      {/* Bottom Narrator Voice & Stage 2 Synthesis Bar */}
      <div className="space-y-2 border-t border-zinc-800/80 bg-zinc-900/60 px-5 py-3">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-4">
            <label className="flex items-center gap-2 text-xs text-zinc-300">
              <Volume2 className="h-4 w-4 text-indigo-400" />
              <span className="text-zinc-400">Narrator:</span>
              <select
                value={selectedVoiceId}
                onChange={(e) => onVoiceChange(e.target.value)}
                className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-100 outline-none focus:border-indigo-500"
              >
                {voices.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name} ({v.language})
                  </option>
                ))}
              </select>
            </label>

            <label className="flex items-center gap-2 text-xs text-zinc-300">
              <span className="text-zinc-400">Speed:</span>
              <input
                type="range"
                min={0.8}
                max={1.4}
                step={0.05}
                value={speechRate}
                onChange={(e) => onSpeechRateChange(parseFloat(e.target.value))}
                className="w-24 accent-indigo-500"
              />
              <span className="w-9 font-mono text-zinc-200">{speechRate.toFixed(2)}x</span>
            </label>

            <button
              type="button"
              disabled={isPreviewing || !chapter.cleaned_text.trim()}
              onClick={() => void handlePreviewVoice()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs font-medium text-zinc-100 transition hover:bg-zinc-800 disabled:opacity-50"
            >
              {isPreviewing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-400" />
              ) : (
                <Play className="h-3.5 w-3.5 text-indigo-400" />
              )}
              Preview Voice
            </button>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={isSynthesizing || !chapter.cleaned_text.trim()}
              onClick={onSynthesizeChapter}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800 disabled:opacity-50"
            >
              <AudioWaveform className="h-3.5 w-3.5 text-indigo-400" />
              This Chapter
            </button>

            {batchProgress ? (
              <button
                type="button"
                onClick={onCancelBatch}
                className="inline-flex items-center gap-2 rounded-lg bg-rose-500/20 px-4 py-2 text-xs font-semibold text-rose-200 ring-1 ring-rose-500/40 transition hover:bg-rose-500/30"
              >
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Stop ({batchProgress.current}/{batchProgress.total}: {batchProgress.chapterTitle})
              </button>
            ) : (
              <button
                type="button"
                disabled={isSynthesizing || enabledChapterCount === 0}
                onClick={onSynthesizeBook}
                className="inline-flex items-center gap-2 rounded-lg bg-indigo-500 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-400 disabled:opacity-50"
              >
                {isSynthesizing ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <AudioWaveform className="h-4 w-4" />
                )}
                Synthesize Full Book ({enabledChapterCount})
              </button>
            )}
          </div>
        </div>

        {(previewError || synthesisError) && (
          <p className="text-xs text-amber-300">{synthesisError || previewError}</p>
        )}

        {previewUrl && (
          <audio controls autoPlay src={previewUrl} className="h-8 w-full max-w-md" />
        )}
      </div>
    </section>
  );
}

const ch = {
  endPageDiff(chapter: StudioChapter): boolean {
    return chapter.end_page !== null && chapter.end_page !== chapter.start_page;
  },
};
