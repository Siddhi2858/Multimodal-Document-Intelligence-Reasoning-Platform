export interface LayoutRegion {
  region_id: string;
  label: string;
  score: number;
  bbox: [number, number, number, number];
  normalized_bbox?: [number, number, number, number];
  pdf_bbox?: [number, number, number, number];
  reading_order?: number;
  text?: string;
  word_count?: number;
}

export interface PageLayoutData {
  page_number: number;
  page_type: "text_heavy" | "table" | "figure" | "mixed";
  page_type_verbose?: string;
  probabilities: {
    text_heavy: number;
    table: number;
    figure: number;
    mixed: number;
  };
  region_count: number;
  regions: LayoutRegion[];
  area_shares?: {
    text: number;
    table: number;
    figure: number;
    header_footer: number;
    page_coverage: number;
  };
  confidence: number;
  has_annotated_image: boolean;
  source?: string;
  width?: number;
  height?: number;
}

export interface DocumentLayoutResponse {
  document_id: string;
  filename: string;
  page_count: number;
  layout_status: "ready" | "pending" | "not_analyzed";
  pages: PageLayoutData[];
}
