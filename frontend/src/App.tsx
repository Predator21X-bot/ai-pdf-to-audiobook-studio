import { useCallback, useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  FolderUp,
  Headphones,
  RefreshCw,
  Server,
  XCircle,
} from "lucide-react";
import { AudiobookPlayer, type ChapterAudioEntry } from "@/components/AudiobookPlayer";
import { ChapterSidebar } from "@/components/ChapterSidebar";
import { DiffWorkspace } from "@/components/DiffWorkspace";
import { UploadDropzone } from "@/components/UploadDropzone";
import {
  analyzePdf,
  exportAudiobookStateless,
  fetchReadiness,
  fetchVoices,
  synthesizeChapterStateless,
} from "@/lib/api";
import type { ReadinessResponse, StudioBook, StudioChapter, VoiceInfo } from "@/lib/types";
import { cn } from "@/lib/utils";

const FALLBACK_VOICES: VoiceInfo[] = [
  { id: "af_heart", name: "Heart (US Female)", language: "en-us", gender: "female" },
  { id: "am_michael", name: "Michael (US Male)", language: "en-us", gender: "male" },
];

export default function App() {
  const [book, setBook] = useState<StudioBook | null>(null);
  const [selectedChapterId, setSelectedChapterId] = useState<string | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const [voices, setVoices] = useState<VoiceInfo[]>(FALLBACK_VOICES);
  const [selectedVoiceId, setSelectedVoiceId] = useState("af_heart");
  const [speechRate, setSpeechRate] = useState(1.0);

  const [audioMap, setAudioMap] = useState<Record<string, ChapterAudioEntry>>({});
  const [isSynthesizing, setIsSynthesizing] = useState(false);
  const [batchProgress, setBatchProgress] = useState<{
    current: number;
    total: number;
    chapterTitle: string;
  } | null>(null);
  const [isExporting, setIsExporting] = useState(false);
  const [synthesisError, setSynthesisError] = useState<string | null>(null);
  const cancelBatchRef = useRef(false);

  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [showReadiness, setShowReadiness] = useState(false);
  const [loadingReadiness, setLoadingReadiness] = useState(false);

  const loadReadiness = useCallback(async () => {
    setLoadingReadiness(true);
    try {
      const data = await fetchReadiness();
      setReadiness(data);
    } catch {
      setReadiness(null);
    } finally {
      setLoadingReadiness(false);
    }
  }, []);

  useEffect(() => {
    void loadReadiness();
    void fetchVoices()
      .then((list) => {
        if (list.length > 0) setVoices(list);
      })
      .catch(() => {
        // fallback voices already loaded
      });
  }, [loadReadiness]);

  const handleUpload = async (file: File, enableAiRepair: boolean) => {
    setIsUploading(true);
    setUploadError(null);
    try {
      const analyzed = await analyzePdf(file, enableAiRepair);
      Object.values(audioMap).forEach((entry) => URL.revokeObjectURL(entry.url));
      setAudioMap({});
      setSynthesisError(null);
      setBook(analyzed);
      const firstEnabled = analyzed.chapters.find((c) => c.is_enabled) ?? analyzed.chapters[0];
      setSelectedChapterId(firstEnabled?.id ?? null);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Failed to analyze PDF");
    } finally {
      setIsUploading(false);
    }
  };

  const updateChapters = (updater: (chapters: StudioChapter[]) => StudioChapter[]) => {
    setBook((prev) => {
      if (!prev) return prev;
      const next = updater(prev.chapters).map((ch, idx) => ({ ...ch, order_index: idx }));
      return { ...prev, chapters: next };
    });
  };

  const handleToggleChapter = (id: string) => {
    updateChapters((list) =>
      list.map((ch) => (ch.id === id ? { ...ch, is_enabled: !ch.is_enabled } : ch))
    );
  };

  const handleMoveChapter = (id: string, direction: "up" | "down") => {
    updateChapters((list) => {
      const idx = list.findIndex((c) => c.id === id);
      const swap = direction === "up" ? idx - 1 : idx + 1;
      if (idx === -1 || swap < 0 || swap >= list.length) return list;
      const copy = [...list];
      [copy[idx], copy[swap]] = [copy[swap], copy[idx]];
      return copy;
    });
  };

  const handleMergeWithNext = (id: string) => {
    updateChapters((list) => {
      const idx = list.findIndex((c) => c.id === id);
      if (idx === -1 || idx >= list.length - 1) return list;
      const first = list[idx];
      const second = list[idx + 1];
      const mergedCleaned = `${first.cleaned_text}\n\n${second.cleaned_text}`.trim();
      const merged: StudioChapter = {
        ...first,
        end_page: second.end_page ?? first.end_page,
        raw_text: `${first.raw_text}\n\n${second.raw_text}`.trim(),
        cleaned_text: mergedCleaned,
        word_count: mergedCleaned.split(/\s+/).filter(Boolean).length,
        has_ocr_pages: first.has_ocr_pages || second.has_ocr_pages,
      };
      return [...list.slice(0, idx), merged, ...list.slice(idx + 2)];
    });
  };

  const handleSplitChapter = (id: string) => {
    updateChapters((list) => {
      const idx = list.findIndex((c) => c.id === id);
      if (idx === -1) return list;
      const target = list[idx];
      const paras = target.cleaned_text.split("\n\n").filter((p) => p.trim());
      if (paras.length < 2) return list;

      const mid = Math.ceil(paras.length / 2);
      const part1Text = paras.slice(0, mid).join("\n\n");
      const part2Text = paras.slice(mid).join("\n\n");

      const firstHalf: StudioChapter = {
        ...target,
        title: `${target.title} (Part 1)`,
        cleaned_text: part1Text,
        word_count: part1Text.split(/\s+/).filter(Boolean).length,
      };
      const secondHalf: StudioChapter = {
        ...target,
        id: crypto.randomUUID(),
        title: `${target.title} (Part 2)`,
        cleaned_text: part2Text,
        word_count: part2Text.split(/\s+/).filter(Boolean).length,
      };

      return [...list.slice(0, idx), firstHalf, secondHalf, ...list.slice(idx + 1)];
    });
  };

  const selectedChapter =
    book?.chapters.find((c) => c.id === selectedChapterId) ?? book?.chapters[0] ?? null;

  const synthesizeOneChapter = async (ch: StudioChapter) => {
    const { blob, durationMs } = await synthesizeChapterStateless(
      ch.title,
      ch.cleaned_text,
      selectedVoiceId,
      speechRate
    );
    const url = URL.createObjectURL(blob);
    const ext = blob.type.includes("mp4") ? "m4a" : "wav";
    const safeName = ch.title.replace(/[^A-Za-z0-9._ -]+/g, "").trim() || "chapter";
    setAudioMap((prev) => {
      if (prev[ch.id]) {
        URL.revokeObjectURL(prev[ch.id].url);
      }
      return {
        ...prev,
        [ch.id]: {
          url,
          blob,
          durationMs,
          filename: `${safeName}.${ext}`,
        },
      };
    });
  };

  const handleSynthesizeCurrentChapter = async () => {
    if (!selectedChapter) return;
    setIsSynthesizing(true);
    setSynthesisError(null);
    try {
      await synthesizeOneChapter(selectedChapter);
    } catch (err) {
      setSynthesisError(err instanceof Error ? err.message : "Chapter synthesis failed");
    } finally {
      setIsSynthesizing(false);
    }
  };

  const handleSynthesizeFullBook = async () => {
    if (!book) return;
    const targets = book.chapters.filter((ch) => ch.is_enabled && ch.cleaned_text.trim());
    if (targets.length === 0) return;

    cancelBatchRef.current = false;
    setIsSynthesizing(true);
    setSynthesisError(null);

    try {
      for (let i = 0; i < targets.length; i++) {
        if (cancelBatchRef.current) break;
        const ch = targets[i];
        setBatchProgress({ current: i + 1, total: targets.length, chapterTitle: ch.title });
        if (audioMap[ch.id]) continue; // skip already-synthesized chapters
        await synthesizeOneChapter(ch);
      }
    } catch (err) {
      setSynthesisError(err instanceof Error ? err.message : "Book synthesis failed");
    } finally {
      setBatchProgress(null);
      setIsSynthesizing(false);
    }
  };

  const handleExportAudiobook = async (format: "MP3_ZIP" | "M4B") => {
    if (!book) return;
    const ready = book.chapters
      .filter((ch) => Boolean(audioMap[ch.id]))
      .map((ch) => ({
        title: ch.title,
        durationMs: audioMap[ch.id].durationMs,
        blob: audioMap[ch.id].blob,
        filename: audioMap[ch.id].filename,
      }));
    if (ready.length === 0) return;

    setIsExporting(true);
    setSynthesisError(null);
    try {
      const archiveBlob = await exportAudiobookStateless({
        bookTitle: book.title,
        author: book.author,
        format,
        chapters: ready,
      });
      const url = URL.createObjectURL(archiveBlob);
      const a = document.createElement("a");
      a.href = url;
      const safeTitle = book.title.replace(/[^A-Za-z0-9._ -]+/g, "_").trim() || "audiobook";
      a.download = format === "M4B" ? `${safeTitle}.m4b` : `${safeTitle}_audiobook.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setSynthesisError(err instanceof Error ? err.message : "Export failed");
    } finally {
      setIsExporting(false);
    }
  };

  const readyCount = readiness
    ? Object.values(readiness.dependencies).filter((d) => d.ok).length
    : 0;
  const totalDeps = readiness ? Object.keys(readiness.dependencies).length : 0;

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-zinc-950 text-zinc-100">
      {/* Top Studio Navbar */}
      <header className="flex shrink-0 items-center justify-between border-b border-zinc-800/80 bg-zinc-950 px-5 py-3">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500/15 text-indigo-400 ring-1 ring-indigo-500/30">
            <Headphones className="h-4 w-4" />
          </div>
          <div>
            <h1 className="text-sm font-semibold tracking-tight">Audiobook Studio</h1>
            <p className="text-[11px] text-zinc-400">
              {book ? "Stage 1 Review Workspace" : "Local AI PDF-to-Audiobook Pipeline"}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          {book && (
            <button
              type="button"
              onClick={() => {
                setBook(null);
                setSelectedChapterId(null);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800"
            >
              <FolderUp className="h-3.5 w-3.5" />
              New PDF
            </button>
          )}

          <button
            type="button"
            onClick={() => setShowReadiness((v) => !v)}
            className="inline-flex items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:bg-zinc-800"
          >
            <Server className="h-3.5 w-3.5 text-indigo-400" />
            <span>
              System {readiness ? `${readyCount}/${totalDeps}` : "Offline"}
            </span>
          </button>
        </div>
      </header>

      {/* Collapsible System Readiness Drawer */}
      {showReadiness && (
        <div className="shrink-0 border-b border-zinc-800/80 bg-zinc-900/60 px-5 py-3">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
              Infrastructure Readiness
            </span>
            <button
              type="button"
              onClick={() => void loadReadiness()}
              disabled={loadingReadiness}
              className="inline-flex items-center gap-1 text-xs text-zinc-400 hover:text-zinc-200"
            >
              <RefreshCw className={cn("h-3 w-3", loadingReadiness && "animate-spin")} />
              Refresh
            </button>
          </div>
          {readiness ? (
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
              {Object.entries(readiness.dependencies).map(([name, dep]) => (
                <div
                  key={name}
                  className="flex items-start justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-950/70 px-3 py-2"
                >
                  <div className="min-w-0">
                    <div className="text-[11px] font-semibold uppercase text-zinc-300">{name}</div>
                    <div className="truncate text-[11px] text-zinc-500" title={dep.detail}>
                      {dep.detail}
                    </div>
                  </div>
                  {dep.ok ? (
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                  ) : (
                    <XCircle className="h-4 w-4 shrink-0 text-amber-400" />
                  )}
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-amber-300">
              Backend API unreachable on port 8000. Start FastAPI or Docker Compose to inspect live readiness.
            </p>
          )}
        </div>
      )}

      {/* Main Content: Upload Landing OR Two-Pane Studio Review Workspace */}
      {!book ? (
        <main className="flex flex-1 items-center justify-center overflow-y-auto px-6 py-12">
          <UploadDropzone
            isUploading={isUploading}
            error={uploadError}
            onUpload={handleUpload}
          />
        </main>
      ) : (
        <>
          <main className="grid min-h-0 flex-1 grid-cols-1 grid-rows-[minmax(0,1fr)] overflow-hidden md:grid-cols-[320px_1fr]">
            <ChapterSidebar
              book={book}
              selectedChapterId={selectedChapter?.id ?? null}
              synthesizedChapterIds={new Set(Object.keys(audioMap))}
              onSelectChapter={setSelectedChapterId}
              onToggleChapter={handleToggleChapter}
              onMoveChapter={handleMoveChapter}
              onMergeWithNext={handleMergeWithNext}
              onSplitChapter={handleSplitChapter}
            />
            {selectedChapter && (
              <DiffWorkspace
                chapter={selectedChapter}
                voices={voices}
                selectedVoiceId={selectedVoiceId}
                speechRate={speechRate}
                isSynthesizing={isSynthesizing}
                batchProgress={batchProgress}
                synthesisError={synthesisError}
                enabledChapterCount={book.chapters.filter((c) => c.is_enabled).length}
                onVoiceChange={setSelectedVoiceId}
                onSpeechRateChange={setSpeechRate}
                onSynthesizeChapter={() => void handleSynthesizeCurrentChapter()}
                onSynthesizeBook={() => void handleSynthesizeFullBook()}
                onCancelBatch={() => {
                  cancelBatchRef.current = true;
                }}
                onUpdateTitle={(title) =>
                  updateChapters((list) =>
                    list.map((c) => (c.id === selectedChapter.id ? { ...c, title } : c))
                  )
                }
                onUpdateCleanedText={(cleaned_text) =>
                  updateChapters((list) =>
                    list.map((c) =>
                      c.id === selectedChapter.id
                        ? {
                            ...c,
                            cleaned_text,
                            word_count: cleaned_text.split(/\s+/).filter(Boolean).length,
                          }
                        : c
                    )
                  )
                }
              />
            )}
          </main>
          <AudiobookPlayer
            bookId={book.id}
            bookTitle={book.title}
            chapters={book.chapters}
            audioMap={audioMap}
            activeChapterId={selectedChapter?.id ?? null}
            isExporting={isExporting}
            onSelectChapter={setSelectedChapterId}
            onExportAudiobook={(fmt) => void handleExportAudiobook(fmt)}
          />
        </>
      )}
    </div>
  );
}
