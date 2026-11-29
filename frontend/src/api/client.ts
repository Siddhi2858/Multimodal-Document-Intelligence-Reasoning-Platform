/**
 * api/client.ts
 * -------------
 * All calls to the FastAPI backend live here, so pages never use fetch directly.
 *
 * The backend address comes from VITE_API_URL (frontend/.env) and defaults to
 * http://localhost:8000/api for local development.
 */

import type { DocumentRecord } from "../types/document";
import type { PastQuery } from "./../types/history";
import type { QuestionResponse, QuestionSource } from "../types/qa";
import type { DocumentLayoutResponse, PageLayoutData } from "../types/layout";

const API_BASE: string =
  (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000/api";

const DEFAULT_TIMEOUT_MS = 35_000; // 35 seconds client timeout

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** Fetch JSON from the backend with timeout and turn failures into readable ApiErrors. */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);

  // Link caller signal if provided
  if (init?.signal) {
    init.signal.addEventListener("abort", () => controller.abort());
  }

  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: controller.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiError(
        408,
        "The request timed out. The AI service may be busy — please try again in a moment.",
      );
    }
    throw new ApiError(
      0,
      "Cannot reach the backend. Check that the server is running on port 8000.",
    );
  } finally {
    clearTimeout(timeoutId);
  }

  if (!response.ok) {
    let message = response.statusText || "Request failed";

    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") {
        message = body.detail;
      }
    } catch {
      // The error response had no JSON body; keep the status text.
    }

    // Friendly messages for known server codes
    if (response.status === 503 && !message.includes("overloaded")) {
      message = "The AI service is currently unavailable or experiencing high demand. Please try again.";
    } else if (response.status === 504) {
      message = "The request timed out while generating the answer. Please try again.";
    }

    throw new ApiError(response.status, message);
  }

  return (await response.json()) as T;
}

/** GET /api/documents */
export function getDocuments(): Promise<DocumentRecord[]> {
  return request<DocumentRecord[]>("/documents");
}

/** GET /api/documents/{id} */
export function getDocument(documentId: string): Promise<DocumentRecord> {
  return request<DocumentRecord>(`/documents/${encodeURIComponent(documentId)}`);
}

/** POST /api/documents/upload — returns the new record with status "processing". */
export function uploadPdf(file: File): Promise<DocumentRecord> {
  const form = new FormData();
  form.append("file", file);

  // No Content-Type header: the browser adds the multipart boundary itself.
  return request<DocumentRecord>("/documents/upload", { method: "POST", body: form });
}

/** POST /api/documents/{id}/ask — retrieve passages and generate a cited answer. */
export function askQuestion(documentId: string, question: string): Promise<QuestionResponse> {
  return request<QuestionResponse>(`/documents/${encodeURIComponent(documentId)}/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
}

/** GET /api/history — saved questions, newest first. */
export function getHistory(): Promise<PastQuery[]> {
  return request<PastQuery[]>("/history");
}

/** GET /api/documents/{id}/layout — full document layout and page classifications. */
export function getDocumentLayout(documentId: string): Promise<DocumentLayoutResponse> {
  return request<DocumentLayoutResponse>(`/documents/${encodeURIComponent(documentId)}/layout`);
}

/** GET /api/documents/{id}/pages/{n}/layout — single page layout and regions. */
export function getPageLayout(documentId: string, pageNumber: number): Promise<PageLayoutData> {
  return request<PageLayoutData>(`/documents/${encodeURIComponent(documentId)}/pages/${pageNumber}/layout`);
}

/** POST /api/documents/{id}/layout/analyze — run layout detection on demand. */
export function triggerLayoutAnalysis(documentId: string): Promise<{ document_id: string; status: string; message: string }> {
  return request<{ document_id: string; status: string; message: string }>(
    `/documents/${encodeURIComponent(documentId)}/layout/analyze`,
    { method: "POST" }
  );
}

/** Get image URL for rendered page with optional zoom. */
export function getPageImageUrl(documentId: string, pageNumber: number, zoom?: number): string {
  const query = zoom ? `?zoom=${zoom}` : "";
  return `${API_BASE}/documents/${encodeURIComponent(documentId)}/pages/${pageNumber}/image${query}`;
}

export interface RawPageLayout {
  width: number;
  height: number;
  blocks: Array<{ bbox: [number, number, number, number]; text: string }>;
  figures: Array<{ bbox: [number, number, number, number]; text: string }>;
}

/** GET /api/documents/{id}/pages/{n}/layout — returns text blocks and figures from parsed json */
export function getRawPageLayout(documentId: string, pageNumber: number): Promise<RawPageLayout> {
  return request<RawPageLayout>(`/documents/${encodeURIComponent(documentId)}/pages/${pageNumber}/layout`);
}

/** Get image URL for annotated layout page. */
export function getPageAnnotatedImageUrl(documentId: string, pageNumber: number): string {
  return `${API_BASE}/documents/${encodeURIComponent(documentId)}/pages/${pageNumber}/annotated-image`;
}

export interface DocumentBriefing {
  tldr: {
    problem: string;
    methodology: string;
    key_findings: string;
    limitations: string;
  };
  metrics: Array<{
    label: string;
    value: string;
    page: number;
  }>;
  suggested_questions: string[];
  mermaid: string;
  error?: string;
}

/** GET /api/documents/{id}/briefing */
export function getDocumentBriefing(documentId: string, refresh = false): Promise<DocumentBriefing> {
  const query = refresh ? "?refresh=1" : "";
  return request<DocumentBriefing>(`/documents/${encodeURIComponent(documentId)}/briefing${query}`);
}

export interface CompareResponse {
  found: boolean;
  answer: string;
  sources: Record<string, QuestionSource[]>;
}

/** POST /api/compare */
export function compareDocuments(documentIds: string[], question: string): Promise<CompareResponse> {
  return request<CompareResponse>("/compare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ document_ids: documentIds, question }),
  });
}


