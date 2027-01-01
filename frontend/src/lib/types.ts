export type SectionType = "BODY_CHAPTER" | "FRONT_MATTER" | "BACK_MATTER";

export interface CleaningReport {
  total_paragraphs: number;
  anomalous_paragraphs: number;
  llm_repaired_paragraphs: number;
  fidelity_reverts: number;
  llm_skipped_offline: number;
  revert_reasons: string[];
}

export interface StudioChapter {
  id: string;
  order_index: number;
  title: string;
  section_type: SectionType;
  is_enabled: boolean;
  start_page: number | null;
  end_page: number | null;
  word_count: number;
  raw_text: string;
  cleaned_text: string;
  has_ocr_pages: boolean;
  cleaning_report: CleaningReport;
}

export interface StudioBook {
  id: string;
  title: string;
  author: string | null;
  page_count: number;
  cover_data_url: string | null;
  stripped_header_footer_blocks: number;
  ocr_pages: number[];
  ocr_needed_pages: number[];
  chapters: StudioChapter[];
}

export interface VoiceInfo {
  id: string;
  name: string;
  language: string;
  gender: string;
}

export interface DependencyStatus {
  ok: boolean;
  detail: string;
}

export interface ReadinessResponse {
  status: "ready" | "degraded";
  dependencies: Record<string, DependencyStatus>;
}
