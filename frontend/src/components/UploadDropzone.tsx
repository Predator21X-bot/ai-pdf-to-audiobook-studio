import { useRef, useState } from "react";
import { FileUp, Loader2, Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";

interface UploadDropzoneProps {
  isUploading: boolean;
  error: string | null;
  onUpload: (file: File, enableAiRepair: boolean) => void;
}

export function UploadDropzone({ isUploading, error, onUpload }: UploadDropzoneProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [enableAiRepair, setEnableAiRepair] = useState(false);

  const handleFile = (file: File | undefined) => {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      return;
    }
    onUpload(file, enableAiRepair);
  };

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <div
        role="button"
        tabIndex={0}
        onClick={() => !isUploading && inputRef.current?.click()}
        onKeyDown={(e) => {
          if ((e.key === "Enter" || e.key === " ") && !isUploading) {
            inputRef.current?.click();
          }
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setIsDragging(false);
          if (!isUploading) {
            handleFile(e.dataTransfer.files[0]);
          }
        }}
        className={cn(
          "flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed px-8 py-14 text-center transition",
          isDragging
            ? "border-indigo-400 bg-indigo-500/10"
            : "border-zinc-800 bg-zinc-900/40 hover:border-zinc-700 hover:bg-zinc-900/70",
          isUploading && "pointer-events-none opacity-75"
        )}
      >
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,application/pdf"
          className="hidden"
          onChange={(e) => {
            handleFile(e.target.files?.[0]);
            e.target.value = "";
          }}
        />

        <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-indigo-500/15 text-indigo-400 ring-1 ring-indigo-500/30">
          {isUploading ? (
            <Loader2 className="h-7 w-7 animate-spin" />
          ) : (
            <FileUp className="h-7 w-7" />
          )}
        </div>

        <h2 className="mt-5 text-lg font-semibold text-zinc-100">
          {isUploading ? "Extracting, Detecting Chapters & Cleaning..." : "Drop a PDF to Open in Studio"}
        </h2>
        <p className="mt-2 max-w-md text-sm text-zinc-400">
          {isUploading
            ? "Running PyMuPDF layout analysis, header/footer removal, chapter detection, and 3-pass fidelity cleaning."
            : "Drag and drop any digital-native PDF book, report, or article—or click to browse your Mac."}
        </p>

        {!isUploading && (
          <span className="mt-5 inline-flex items-center rounded-lg bg-indigo-500 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-400">
            Choose PDF File
          </span>
        )}
      </div>

      <div className="flex items-center justify-between rounded-xl border border-zinc-800/80 bg-zinc-900/50 px-4 py-3">
        <div className="flex items-center gap-2.5">
          <Sparkles className="h-4 w-4 text-indigo-400" />
          <div>
            <p className="text-xs font-medium text-zinc-200">
              Enable Local Ollama AI Repair (Pass 2)
            </p>
            <p className="text-[11px] text-zinc-400">
              Sends only anomalous paragraphs to local Ollama with automated Fidelity Guardrail.
              Leave off for instant deterministic cleaning.
            </p>
          </div>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={enableAiRepair}
          onClick={() => setEnableAiRepair((v) => !v)}
          className={cn(
            "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors",
            enableAiRepair ? "bg-indigo-500" : "bg-zinc-700"
          )}
        >
          <span
            className={cn(
              "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow transition",
              enableAiRepair ? "translate-x-5" : "translate-x-0"
            )}
          />
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}
    </div>
  );
}
