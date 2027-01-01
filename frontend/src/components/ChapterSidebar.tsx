import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  BookOpen,
  Combine,
  Headphones,
  Scissors,
  ShieldAlert,
} from "lucide-react";
import type { SectionType, StudioBook, StudioChapter } from "@/lib/types";
import { cn } from "@/lib/utils";

interface ChapterSidebarProps {
  book: StudioBook;
  selectedChapterId: string | null;
  synthesizedChapterIds: Set<string>;
  onSelectChapter: (id: string) => void;
  onToggleChapter: (id: string) => void;
  onMoveChapter: (id: string, direction: "up" | "down") => void;
  onMergeWithNext: (id: string) => void;
  onSplitChapter: (id: string) => void;
}

const SECTION_BADGE: Record<SectionType, { label: string; className: string }> = {
  BODY_CHAPTER: {
    label: "BODY",
    className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
  },
  FRONT_MATTER: {
    label: "FRONT",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-300",
  },
  BACK_MATTER: {
    label: "BACK",
    className: "border-zinc-700 bg-zinc-800/80 text-zinc-400",
  },
};

function estimateMinutes(words: number): number {
  return Math.max(1, Math.round(words / 155));
}

export function ChapterSidebar({
  book,
  selectedChapterId,
  synthesizedChapterIds,
  onSelectChapter,
  onToggleChapter,
  onMoveChapter,
  onMergeWithNext,
  onSplitChapter,
}: ChapterSidebarProps) {
  const enabledChapters = book.chapters.filter((ch) => ch.is_enabled);
  const totalEnabledWords = enabledChapters.reduce((acc, ch) => acc + ch.word_count, 0);

  return (
    <aside className="flex h-full min-h-0 flex-col overflow-hidden border-r border-zinc-800/80 bg-zinc-950">
      {/* Book Metadata Header */}
      <div className="border-b border-zinc-800/80 p-4">
        <div className="flex gap-3">
          {book.cover_data_url ? (
            <img
              src={book.cover_data_url}
              alt={`${book.title} cover`}
              className="h-16 w-12 shrink-0 rounded-md border border-zinc-800 object-cover"
            />
          ) : (
            <div className="flex h-16 w-12 shrink-0 items-center justify-center rounded-md border border-zinc-800 bg-zinc-900 text-zinc-500">
              <BookOpen className="h-5 w-5" />
            </div>
          )}
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-sm font-semibold text-zinc-100" title={book.title}>
              {book.title}
            </h2>
            {book.author && (
              <p className="truncate text-xs text-zinc-400">{book.author}</p>
            )}
            <div className="mt-2 flex flex-wrap gap-1.5 text-[11px] text-zinc-400">
              <span className="rounded bg-zinc-900 px-1.5 py-0.5 ring-1 ring-zinc-800">
                {book.page_count} pages
              </span>
              <span className="rounded bg-zinc-900 px-1.5 py-0.5 ring-1 ring-zinc-800">
                ~{estimateMinutes(totalEnabledWords)} min
              </span>
              {book.stripped_header_footer_blocks > 0 && (
                <span className="rounded bg-indigo-500/10 px-1.5 py-0.5 text-indigo-300 ring-1 ring-indigo-500/20">
                  {book.stripped_header_footer_blocks} headers stripped
                </span>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Chapter Count Bar */}
      <div className="flex items-center justify-between border-b border-zinc-800/60 px-4 py-2 text-xs text-zinc-400">
        <span>
          Chapters ({enabledChapters.length}/{book.chapters.length} enabled)
        </span>
        <span className="font-mono text-[11px] text-zinc-500">
          {totalEnabledWords.toLocaleString()} words
        </span>
      </div>

      {/* Chapter List */}
      <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto p-3">
        {book.chapters.map((ch: StudioChapter, idx: number) => {
          const isSelected = ch.id === selectedChapterId;
          const badge = SECTION_BADGE[ch.section_type];
          const hasFidelityRevert = ch.cleaning_report.fidelity_reverts > 0;

          return (
            <div
              key={ch.id}
              onClick={() => onSelectChapter(ch.id)}
              className={cn(
                "group cursor-pointer rounded-xl border p-2.5 transition",
                isSelected
                  ? "border-indigo-500/50 bg-indigo-500/10"
                  : "border-zinc-800/70 bg-zinc-900/40 hover:border-zinc-700 hover:bg-zinc-900/70",
                !ch.is_enabled && "opacity-60"
              )}
            >
              <div className="flex items-start gap-2.5">
                <input
                  type="checkbox"
                  checked={ch.is_enabled}
                  onClick={(e) => e.stopPropagation()}
                  onChange={() => onToggleChapter(ch.id)}
                  className="mt-1 h-3.5 w-3.5 rounded border-zinc-700 bg-zinc-900 accent-indigo-500"
                  title="Include chapter in audiobook"
                />

                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono text-[10px] text-zinc-500">
                      {String(idx + 1).padStart(2, "0")}
                    </span>
                    <span className="truncate text-xs font-medium text-zinc-100" title={ch.title}>
                      {ch.title}
                    </span>
                  </div>

                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[10px]">
                    <span className={cn("rounded border px-1.5 py-0.5 font-medium", badge.className)}>
                      {badge.label}
                    </span>
                    {ch.start_page !== null && (
                      <span className="text-zinc-500">
                        p.{ch.start_page}
                        {ch.end_page && ch.end_page !== ch.start_page ? `–${ch.end_page}` : ""}
                      </span>
                    )}
                    <span className="text-zinc-500">{ch.word_count.toLocaleString()}w</span>

                    {ch.has_ocr_pages && (
                      <span
                        className="inline-flex items-center gap-0.5 text-amber-400"
                        title="Contains OCR-flagged page(s)"
                      >
                        <AlertTriangle className="h-3 w-3" />
                        OCR
                      </span>
                    )}
                    {hasFidelityRevert && (
                      <span
                        className="inline-flex items-center gap-0.5 text-rose-400"
                        title="Fidelity Guardrail auto-reverted drifted LLM edit(s)"
                      >
                        <ShieldAlert className="h-3 w-3" />
                        Reverted
                      </span>
                    )}
                    {synthesizedChapterIds.has(ch.id) && (
                      <span
                        className="inline-flex items-center gap-0.5 text-indigo-400"
                        title="Audio ready to play"
                      >
                        <Headphones className="h-3 w-3" />
                        Audio
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* Structural Action Controls */}
              <div
                onClick={(e) => e.stopPropagation()}
                className="mt-2 flex items-center justify-end gap-1 border-t border-zinc-800/60 pt-1.5 opacity-0 transition group-hover:opacity-100"
              >
                <button
                  type="button"
                  disabled={idx === 0}
                  onClick={() => onMoveChapter(ch.id, "up")}
                  className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 disabled:opacity-30"
                  title="Move chapter up"
                >
                  <ArrowUp className="h-3 w-3" />
                </button>
                <button
                  type="button"
                  disabled={idx === book.chapters.length - 1}
                  onClick={() => onMoveChapter(ch.id, "down")}
                  className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 disabled:opacity-30"
                  title="Move chapter down"
                >
                  <ArrowDown className="h-3 w-3" />
                </button>
                <button
                  type="button"
                  disabled={idx === book.chapters.length - 1}
                  onClick={() => onMergeWithNext(ch.id)}
                  className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 disabled:opacity-30"
                  title="Merge with next chapter"
                >
                  <Combine className="h-3 w-3" />
                </button>
                <button
                  type="button"
                  disabled={ch.cleaned_text.split("\n\n").length < 2}
                  onClick={() => onSplitChapter(ch.id)}
                  className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 disabled:opacity-30"
                  title="Split chapter at midpoint paragraph"
                >
                  <Scissors className="h-3 w-3" />
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </aside>
  );
}
