import { useEffect, useRef, useState } from "react";
import {
  Download,
  Pause,
  Play,
  RotateCcw,
  RotateCw,
  SkipBack,
  SkipForward,
  Volume2,
} from "lucide-react";
import type { StudioChapter } from "@/lib/types";

export interface ChapterAudioEntry {
  url: string;
  blob: Blob;
  durationMs: number;
  filename: string;
}

interface AudiobookPlayerProps {
  bookId: string;
  bookTitle: string;
  chapters: StudioChapter[];
  audioMap: Record<string, ChapterAudioEntry>;
  activeChapterId: string | null;
  isExporting: boolean;
  onSelectChapter: (chapterId: string) => void;
  onExportAudiobook: (format: "MP3_ZIP" | "M4B") => void;
}

const SPEEDS = [0.75, 1.0, 1.25, 1.5, 1.75, 2.0];

function formatTime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function AudiobookPlayer({
  bookId,
  bookTitle,
  chapters,
  audioMap,
  activeChapterId,
  isExporting,
  onSelectChapter,
  onExportAudiobook,
}: AudiobookPlayerProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [speed, setSpeed] = useState(1.0);

  const playableChapters = chapters.filter((ch) => Boolean(audioMap[ch.id]));
  const currentIdx = playableChapters.findIndex((ch) => ch.id === activeChapterId);
  const currentChapter =
    currentIdx >= 0 ? playableChapters[currentIdx] : playableChapters[0] ?? null;
  const activeAudio = currentChapter ? audioMap[currentChapter.id] : null;

  useEffect(() => {
    const el = audioRef.current;
    if (!el || !activeAudio) return;
    el.playbackRate = speed;
  }, [speed, activeAudio]);

  useEffect(() => {
    const el = audioRef.current;
    if (!el || !currentChapter || !activeAudio) return;
    const saved = localStorage.getItem(`audiobook:${bookId}:${currentChapter.id}:pos`);
    if (saved) {
      const pos = Number(saved);
      if (Number.isFinite(pos) && pos > 0) {
        el.currentTime = pos;
        setCurrentTime(pos);
      }
    } else {
      setCurrentTime(0);
    }
  }, [bookId, currentChapter, activeAudio]);

  if (!currentChapter || !activeAudio) {
    return null;
  }

  const togglePlay = () => {
    const el = audioRef.current;
    if (!el) return;
    if (el.paused) {
      void el.play();
    } else {
      el.pause();
    }
  };

  const seekBy = (deltaSeconds: number) => {
    const el = audioRef.current;
    if (!el) return;
    el.currentTime = Math.max(0, Math.min(el.duration || 0, el.currentTime + deltaSeconds));
  };

  const goToIndex = (idx: number) => {
    if (idx < 0 || idx >= playableChapters.length) return;
    onSelectChapter(playableChapters[idx].id);
  };

  return (
    <div className="shrink-0 border-t border-zinc-800 bg-zinc-950/95 px-5 py-3 backdrop-blur">
      <audio
        ref={audioRef}
        src={activeAudio.url}
        onPlay={() => setIsPlaying(true)}
        onPause={() => setIsPlaying(false)}
        onLoadedMetadata={(e) => {
          setDuration(e.currentTarget.duration || activeAudio.durationMs / 1000);
          e.currentTarget.playbackRate = speed;
        }}
        onTimeUpdate={(e) => {
          const t = e.currentTarget.currentTime;
          setCurrentTime(t);
          localStorage.setItem(`audiobook:${bookId}:${currentChapter.id}:pos`, String(Math.floor(t)));
        }}
        onEnded={() => {
          setIsPlaying(false);
          if (currentIdx >= 0 && currentIdx < playableChapters.length - 1) {
            goToIndex(currentIdx + 1);
          }
        }}
      />

      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4">
        {/* Track Info */}
        <div className="min-w-0 max-w-xs">
          <p className="truncate text-xs font-semibold text-zinc-100">{currentChapter.title}</p>
          <p className="truncate text-[11px] text-zinc-400">
            {bookTitle} · Track {Math.max(1, currentIdx + 1)} of {playableChapters.length}
          </p>
        </div>

        {/* Transport & Scrubber */}
        <div className="flex flex-1 flex-col items-center gap-1.5 min-w-[260px] max-w-xl">
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={currentIdx <= 0}
              onClick={() => goToIndex(currentIdx - 1)}
              className="rounded-md p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 disabled:opacity-30"
              title="Previous chapter"
            >
              <SkipBack className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => seekBy(-15)}
              className="rounded-md p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
              title="Rewind 15s"
            >
              <RotateCcw className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={togglePlay}
              className="flex h-9 w-9 items-center justify-center rounded-full bg-indigo-500 text-white shadow transition hover:bg-indigo-400"
              title={isPlaying ? "Pause" : "Play"}
            >
              {isPlaying ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4 translate-x-0.5" />}
            </button>
            <button
              type="button"
              onClick={() => seekBy(30)}
              className="rounded-md p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
              title="Forward 30s"
            >
              <RotateCw className="h-4 w-4" />
            </button>
            <button
              type="button"
              disabled={currentIdx < 0 || currentIdx >= playableChapters.length - 1}
              onClick={() => goToIndex(currentIdx + 1)}
              className="rounded-md p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100 disabled:opacity-30"
              title="Next chapter"
            >
              <SkipForward className="h-4 w-4" />
            </button>
          </div>

          <div className="flex w-full items-center gap-2 text-[11px] font-mono text-zinc-400">
            <span className="w-10 text-right">{formatTime(currentTime)}</span>
            <input
              type="range"
              min={0}
              max={duration || 1}
              step={0.5}
              value={Math.min(currentTime, duration || 1)}
              onChange={(e) => {
                const next = Number(e.target.value);
                setCurrentTime(next);
                if (audioRef.current) audioRef.current.currentTime = next;
              }}
              className="h-1 flex-1 accent-indigo-500"
            />
            <span className="w-10">{formatTime(duration)}</span>
          </div>
        </div>

        {/* Speed & Direct Chapter Download */}
        <div className="flex items-center gap-2.5">
          <div className="flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs">
            <Volume2 className="h-3.5 w-3.5 text-indigo-400" />
            <select
              value={speed}
              onChange={(e) => setSpeed(Number(e.target.value))}
              className="bg-transparent font-mono text-xs text-zinc-200 outline-none"
              aria-label="Playback speed"
            >
              {SPEEDS.map((s) => (
                <option key={s} value={s} className="bg-zinc-950">
                  {s.toFixed(2)}x
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            disabled={isExporting}
            onClick={() => onExportAudiobook("MP3_ZIP")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800 disabled:opacity-50"
            title="Download all synthesized chapters as a numbered audiobook ZIP"
          >
            <Download className="h-3.5 w-3.5 text-indigo-400" />
            {isExporting ? "Packaging..." : `Export ZIP (${playableChapters.length})`}
          </button>
        </div>
      </div>
    </div>
  );
}
