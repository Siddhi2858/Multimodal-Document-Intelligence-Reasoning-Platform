import { useMemo, useState, useEffect, useCallback, type FormEvent } from "react";
import {
  askQuestion,
  ApiError,
  getDocumentLayout,
  getPageImageUrl,
  getRawPageLayout,
  type RawPageLayout,
  getDocumentBriefing,
  type DocumentBriefing,
} from "../api/client";
import Button from "../components/ui/Button";
import SmallCaps from "../components/ui/SmallCaps";
import { MermaidRenderer } from "../components/ui/MermaidRenderer";
import { FullScreenPageModal } from "../components/ui/FullScreenPageModal";
import type { QuestionResponse, QuestionSource } from "../types/qa";
import type { DocumentLayoutResponse, PageLayoutData } from "../types/layout";

const LAYOUT_STYLES: Record<string, { label: string; badge: string; color: string; border: string }> = {
  text_heavy: { label: "Text Heavy", badge: "TXT", color: "text-blue-400 bg-blue-950/60", border: "border-blue-800/60" },
  table: { label: "Table", badge: "TBL", color: "text-emerald-400 bg-emerald-950/60", border: "border-emerald-800/60" },
  figure: { label: "Figure", badge: "FIG", color: "text-purple-400 bg-purple-950/60", border: "border-purple-800/60" },
  mixed: { label: "Mixed", badge: "MIX", color: "text-amber-400 bg-amber-950/60", border: "border-amber-800/60" },
};

interface WorkspacePageProps {
  onNavigate: (route: string) => void;
  documentId: string;
  documentTitle: string;
  pageCount: number;
  initialQuestion?: string;
}

interface QaItem {
  id: string;
  question: string;
  response: QuestionResponse | null;
  error: string | null;
}

/** The model sometimes adds **bold** markers; show plain text instead. */
function cleanAnswer(text: string): string {
  return text.replace(/\*\*/g, "").trim();
}

/** Page numbers the answer itself mentions, e.g. "[page 4]". */
function pagesMentioned(answer: string): Set<number> {
  const pages = new Set<number>();
  for (const match of answer.matchAll(/page\s+(\d+)/gi)) {
    pages.add(Number(match[1]));
  }
  return pages;
}

export function WorkspacePage({
  onNavigate,
  documentId,
  documentTitle,
  pageCount,
  initialQuestion = "",
}: WorkspacePageProps) {
  const [workspaceTab, setWorkspaceTab] = useState<"chat" | "overview" | "briefing">("chat");
  const [qaList, setQaList] = useState<QaItem[]>([]);
  const [queryInput, setQueryInput] = useState(initialQuestion);
  const [appliedInitial, setAppliedInitial] = useState(initialQuestion);
  const [isQuerying, setIsQuerying] = useState(false);
  const [activeFolio, setActiveFolio] = useState(1);
  const [activeChunkId, setActiveChunkId] = useState<string | null>(null);
  const [expandedChunks, setExpandedChunks] = useState<Set<string>>(new Set());
  const [layoutData, setLayoutData] = useState<DocumentLayoutResponse | null>(null);
  const [rightPanelTab, setRightPanelTab] = useState<"passages" | "layout" | "image">("passages");
  const [pageDims, setPageDims] = useState<{ width: number; height: number }>({ width: 612, height: 792 });
  const [briefingData, setBriefingData] = useState<DocumentBriefing | null>(null);
  const [isBriefingLoading, setIsBriefingLoading] = useState(false);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [rawLayout, setRawLayout] = useState<RawPageLayout | null>(null);
  const [showBlocks, setShowBlocks] = useState(true);
  const [showFigures, setShowFigures] = useState(true);
  const [showCitations, setShowCitations] = useState(true);
  const [hoveredBlockText, setHoveredBlockText] = useState<string | null>(null);

  // Fetch raw layout for activeFolio
  useEffect(() => {
    let isMounted = true;
    getRawPageLayout(documentId, activeFolio)
      .then((data) => {
        if (isMounted) setRawLayout(data);
      })
      .catch(() => {
        if (isMounted) setRawLayout(null);
      });
    return () => {
      isMounted = false;
    };
  }, [documentId, activeFolio]);

  useEffect(() => {
    let isMounted = true;
    getDocumentLayout(documentId)
      .then((data) => {
        if (isMounted) setLayoutData(data);
      })
      .catch(() => {
        // Layout data not yet computed or doc unanalyzed
      });
    return () => {
      isMounted = false;
    };
  }, [documentId]);

  useEffect(() => {
    let isMounted = true;
    const base = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000/api";
    fetch(`${base}/documents/${encodeURIComponent(documentId)}/pages`)
      .then((r) => r.json())
      .then((pages: Array<{ page_number: number; width?: number; height?: number }>) => {
        if (!isMounted) return;
        const first = pages.find((p) => p.width && p.height);
        if (first?.width && first?.height) setPageDims({ width: first.width, height: first.height });
      })
      .catch(() => {});
    return () => { isMounted = false; };
  }, [documentId]);

  const pageLayoutMap = useMemo(() => {
    const map = new Map<number, PageLayoutData>();
    if (layoutData?.pages) {
      for (const p of layoutData.pages) {
        map.set(p.page_number, p);
      }
    }
    return map;
  }, [layoutData]);

  const layoutCounts = useMemo(() => {
    const counts = { text_heavy: 0, table: 0, figure: 0, mixed: 0, total: 0 };
    for (const p of pageLayoutMap.values()) {
      if (p.page_type in counts) {
        counts[p.page_type as "text_heavy" | "table" | "figure" | "mixed"]++;
        counts.total++;
      }
    }
    return counts;
  }, [pageLayoutMap]);

  // A question chosen from the history drawer fills the input box.
  if (initialQuestion !== appliedInitial) {
    setAppliedInitial(initialQuestion);
    if (initialQuestion) setQueryInput(initialQuestion);
  }

  const pageNumbers = useMemo(
    () => Array.from({ length: pageCount }, (_, index) => index + 1),
    [pageCount],
  );

  // How many answered questions cite each page.
  const citationCount = useMemo(() => {
    const counts = new Map<number, number>();
    for (const item of qaList) {
      if (!item.response?.found) continue;
      for (const page of new Set(item.response.sources.map((s) => s.page_number))) {
        counts.set(page, (counts.get(page) ?? 0) + 1);
      }
    }
    return counts;
  }, [qaList]);

  // Passages retrieved for the page being viewed (newest question first, no repeats).
  const passagesForActivePage = useMemo(() => {
    const seen = new Set<string>();
    const passages: QuestionSource[] = [];
    for (const item of [...qaList].reverse()) {
      for (const source of item.response?.sources ?? []) {
        if (source.page_number === activeFolio && !seen.has(source.chunk_id)) {
          seen.add(source.chunk_id);
          passages.push(source);
        }
      }
    }
    return passages;
  }, [qaList, activeFolio]);

  const showSource = useCallback((source: QuestionSource) => {
    setActiveFolio(source.page_number);
    setActiveChunkId(source.chunk_id);
    setRightPanelTab("image");
  }, []);

  // Clicking a passage in the answer shows or hides its full text.
  const toggleSource = (source: QuestionSource) => {
    showSource(source);
    setExpandedChunks((previous) => {
      const next = new Set(previous);
      if (next.has(source.chunk_id)) next.delete(source.chunk_id);
      else next.add(source.chunk_id);
      return next;
    });
  };

  const selectPage = (pageNumber: number) => {
    setActiveFolio(pageNumber);
    setActiveChunkId(null);
  };

  const handleAsk = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();

    const questionText = queryInput.trim();
    if (!questionText || isQuerying) return;

    setQueryInput("");
    setIsQuerying(true);

    const id = `qa-${Date.now()}`;

    try {
      const response = await askQuestion(documentId, questionText);
      setQaList((previous) => [
        ...previous,
        { id, question: questionText, response, error: null },
      ]);

      const first = response.found ? response.sources[0] : undefined;
      if (first) showSource(first);
    } catch (error) {
      const message =
        error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
      setQaList((previous) => [
        ...previous,
        { id, question: questionText, response: null, error: message },
      ]);
    } finally {
      setIsQuerying(false);
    }
  };

  return (
    <section className="flex min-h-[calc(100vh-62px)] flex-1 flex-col overflow-hidden bg-night">
      <header className="flex shrink-0 flex-col justify-between gap-3 border-b border-rule bg-surface px-4 py-3 sm:flex-row sm:items-center sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <span className="shrink-0 text-xs font-semibold text-brass uppercase font-sans">
            Document:
          </span>
          <span className="truncate font-sans text-sm font-semibold text-parchment">
            {documentTitle}
          </span>
          <span className="hidden font-mono text-xs text-muted sm:inline">
            ({pageCount} pages)
          </span>
        </div>

        <div className="flex shrink-0 gap-1 border border-rule bg-night p-1 rounded-md">
          <button
            onClick={() => setWorkspaceTab("chat")}
            className={`px-3 py-1 text-xs font-medium rounded transition-colors cursor-pointer ${
              workspaceTab === "chat"
                ? "bg-brass font-semibold text-night"
                : "text-muted hover:text-parchment"
            }`}
          >
            Questions &amp; Answers
          </button>
          <button
            onClick={() => setWorkspaceTab("overview")}
            className={`px-3 py-1 text-xs font-medium rounded transition-colors cursor-pointer ${
              workspaceTab === "overview"
                ? "bg-brass font-semibold text-night"
                : "text-muted hover:text-parchment"
            }`}
          >
            Document Overview
          </button>
          <button
            onClick={() => {
              setWorkspaceTab("briefing");
              if (!briefingData && !isBriefingLoading) {
                setIsBriefingLoading(true);
                getDocumentBriefing(documentId)
                  .then((res) => setBriefingData(res))
                  .catch((err) => console.error(err))
                  .finally(() => setIsBriefingLoading(false));
              }
            }}
            className={`px-3 py-1 text-xs font-medium rounded transition-colors cursor-pointer ${
              workspaceTab === "briefing"
                ? "bg-brass font-semibold text-night"
                : "text-muted hover:text-parchment"
            }`}
          >
            Executive Briefing
          </button>
        </div>
      </header>

      {workspaceTab === "chat" ? (
        <div className="flex min-h-0 flex-1 overflow-hidden">
          <aside className="flex w-16 shrink-0 flex-col justify-between overflow-y-auto border-r border-rule bg-surface/80 py-3 sm:w-[92px]">
            <div className="flex flex-col items-center gap-1.5 px-2">
              <span className="font-sans text-[11px] uppercase tracking-wider font-semibold text-muted mb-1">
                Pages
              </span>

              {pageNumbers.map((pageNumber) => {
                const selected = pageNumber === activeFolio;
                const hasCitation = citationCount.has(pageNumber);
                const pageLayout = pageLayoutMap.get(pageNumber);
                const layoutStyle = pageLayout ? LAYOUT_STYLES[pageLayout.page_type] : null;

                return (
                  <button
                    key={pageNumber}
                    onClick={() => selectPage(pageNumber)}
                    title={
                      hasCitation
                        ? `Page ${pageNumber} (${layoutStyle?.label ?? "Page"}) · cited by ${citationCount.get(pageNumber)} question${
                            citationCount.get(pageNumber) === 1 ? "" : "s"
                          }`
                        : `Page ${pageNumber}${layoutStyle ? ` · ${layoutStyle.label}` : ""}`
                    }
                    className={`flex h-8 w-full items-center justify-between rounded-xs border px-1.5 text-left font-mono text-[10px] transition-all cursor-pointer ${
                      selected
                        ? "border-brass bg-raised text-brass font-bold shadow-xs"
                        : hasCitation
                          ? "border-brass/40 bg-surface text-parchment hover:border-brass/70"
                          : "border-rule/60 bg-night/70 text-muted hover:border-muted"
                    }`}
                  >
                    <span>p.{String(pageNumber).padStart(2, "0")}</span>
                    <div className="flex items-center gap-1">
                      {layoutStyle && (
                        <span
                          className={`rounded px-1 py-0.5 text-[8px] font-sans font-semibold border ${layoutStyle.color} ${layoutStyle.border}`}
                        >
                          {layoutStyle.badge}
                        </span>
                      )}
                      {hasCitation && <span className="h-1.5 w-1.5 rounded-full bg-brass shrink-0" />}
                    </div>
                  </button>
                );
              })}
            </div>

            <div className="border-t border-rule pt-2 text-center font-mono text-[10px] text-muted">
              {pageCount} pages
            </div>
          </aside>

          <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
            <div className="flex-1 space-y-8 overflow-y-auto px-4 py-6 sm:px-8 lg:px-10">
              <div className="mx-auto max-w-reading space-y-8">
                {qaList.length === 0 && !isQuerying && (
                  <div className="space-y-2 rounded-lg border border-rule bg-surface/80 p-6 text-center">
                    <h2 className="font-serif text-lg text-parchment">
                      Ask your first question
                    </h2>
                    <p className="text-xs text-muted">
                      Type a question below. The answer is written from passages found in
                      this document, with the pages they came from.
                    </p>
                  </div>
                )}

                {qaList.map((qa, questionIndex) => {
                  const mentioned = qa.response ? pagesMentioned(qa.response.answer) : new Set<number>();

                  return (
                    <article
                      key={qa.id}
                      className="space-y-3.5 border-b border-rule pb-7 last:border-0"
                    >
                      <div className="flex items-baseline gap-2.5">
                        <span className="rounded border border-brass/50 bg-brass/10 px-2 py-0.5 font-mono text-xs font-semibold text-brass">
                          Q{questionIndex + 1}
                        </span>
                        <h2 className="font-sans text-lg font-semibold leading-snug text-parchment sm:text-xl">
                          {qa.question}
                        </h2>
                      </div>

                      <div className="space-y-3.5 sm:pl-7">
                        {qa.error ? (
                          <div className="space-y-2 rounded-lg border border-ember/40 bg-ember/10 p-4 text-sm text-ember">
                            <div className="flex items-start justify-between gap-3">
                              <span>{qa.error}</span>
                              <button
                                type="button"
                                onClick={() => setQueryInput(qa.question)}
                                className="shrink-0 text-xs font-semibold text-brass hover:underline cursor-pointer"
                                title="Load this question back into the input box to try again"
                              >
                                Retry question ↺
                              </button>
                            </div>
                          </div>
                        ) : qa.response && !qa.response.found ? (
                          <div className="space-y-2 rounded-lg border border-rule bg-surface/80 p-4">
                            <h3 className="font-sans text-sm font-semibold text-parchment">
                              No direct answer found in this document.
                            </h3>
                            <p className="text-xs text-muted">
                              Try rephrasing your question or using words that appear in the
                              document.
                            </p>
                          </div>
                        ) : qa.response ? (
                          <>
                            <div className="whitespace-pre-wrap text-sm font-sans leading-relaxed text-parchment/95 sm:text-[15px]">
                              {cleanAnswer(qa.response.answer)}
                            </div>

                            <div className="space-y-2 border-t border-rule/70 pt-3">
                              <SmallCaps>Source Pages &amp; Passages</SmallCaps>
                              {qa.response.sources.map((source, sourceIndex) => {
                                const expanded = expandedChunks.has(source.chunk_id);

                                return (
                                <button
                                  key={source.chunk_id}
                                  onClick={() => toggleSource(source)}
                                  aria-expanded={expanded}
                                  className="flex w-full flex-col justify-between gap-2 rounded border border-rule bg-surface p-3 text-left transition-all hover:border-brass/70 hover:bg-raised/70 sm:flex-row sm:items-center cursor-pointer"
                                >
                                  <span className="font-serif text-xs italic text-parchment/90">
                                    <span className="mr-2 font-mono not-italic text-brass font-bold">
                                      [{sourceIndex + 1}]
                                    </span>
                                    {expanded ? source.text || source.snippet : source.snippet}
                                    <span className="mt-1.5 block font-sans text-[11px] not-italic text-muted">
                                      {expanded ? "Show less ▲" : "Show full passage ▼"}
                                    </span>
                                  </span>
                                  <span className="shrink-0 font-mono text-xs text-brass font-medium">
                                    Page {source.page_number} · Match {(source.score * 100).toFixed(0)}%
                                    {mentioned.has(source.page_number) && (
                                      <span className="ml-2 rounded border border-verdigris/40 bg-verdigris/10 px-1.5 py-0.5 text-[10px] text-verdigris">
                                        cited
                                      </span>
                                    )}
                                  </span>
                                </button>
                                );
                              })}
                            </div>
                          </>
                        ) : null}
                      </div>
                    </article>
                  );
                })}

                {isQuerying && (
                  <div className="space-y-2.5 py-3 sm:pl-7">
                    <p className="font-sans text-sm italic text-brass">
                      Searching the document and writing an answer…
                    </p>
                    <div className="h-1 max-w-md overflow-hidden rounded bg-night border border-rule">
                      <div className="animate-brass-sweep h-full w-1/3 bg-brass" />
                    </div>
                  </div>
                )}
              </div>
            </div>

            <div className="shrink-0 border-t border-rule bg-surface p-4 sm:px-8">
              <form
                onSubmit={handleAsk}
                className="mx-auto flex max-w-reading items-center gap-3"
              >
                <input
                  value={queryInput}
                  onChange={(event) => setQueryInput(event.target.value)}
                  placeholder="Ask a question about this document…"
                  disabled={isQuerying}
                  className="min-w-0 flex-1 rounded border border-rule bg-night px-3 py-2 text-sm text-parchment placeholder:text-muted/60 focus:border-brass focus:outline-none"
                />
                <Button
                  type="submit"
                  variant="primary"
                  disabled={isQuerying || !queryInput.trim()}
                >
                  {isQuerying ? "Answering…" : "Ask Question"}
                </Button>
              </form>
              <p className="mx-auto mt-2 max-w-reading text-center font-sans text-xs text-muted/70">
                Answers are generated from the retrieved passages. Check the cited pages
                before relying on them.
              </p>
            </div>
          </div>

          <aside className="hidden w-[350px] shrink-0 space-y-4 overflow-y-auto border-l border-rule bg-surface p-4 xl:block">
            {/* Header with active page info & layout mode switcher */}
            <div className="flex items-center justify-between gap-2 border-b border-rule pb-2.5">
              <div className="flex items-center gap-1.5">
                <span className="font-mono text-xs font-bold text-brass">
                  PAGE {String(activeFolio).padStart(2, "0")}
                </span>
                {(() => {
                  const pl = pageLayoutMap.get(activeFolio);
                  const st = pl ? LAYOUT_STYLES[pl.page_type] : null;
                  return st ? (
                    <span className={`rounded px-1.5 py-0.5 text-[9px] font-sans font-semibold border ${st.color} ${st.border}`}>
                      {st.label}
                    </span>
                  ) : null;
                })()}
              </div>

              <div className="flex rounded border border-rule bg-night text-[10px]">
                <button
                  type="button"
                  onClick={() => setRightPanelTab("passages")}
                  className={`px-2 py-0.5 rounded cursor-pointer transition-colors ${
                    rightPanelTab === "passages"
                      ? "bg-brass text-night font-bold"
                      : "text-muted hover:text-parchment"
                  }`}
                >
                  Passages
                </button>
                <button
                  type="button"
                  onClick={() => setRightPanelTab("image")}
                  className={`px-2 py-0.5 rounded cursor-pointer transition-colors ${
                    rightPanelTab === "image"
                      ? "bg-brass text-night font-bold"
                      : "text-muted hover:text-parchment"
                  }`}
                >
                  Page Image
                </button>
                <button
                  type="button"
                  onClick={() => setRightPanelTab("layout")}
                  className={`px-2 py-0.5 rounded cursor-pointer transition-colors ${
                    rightPanelTab === "layout"
                      ? "bg-brass text-night font-bold"
                      : "text-muted hover:text-parchment"
                  }`}
                >
                  Annotated Page
                </button>
              </div>
            </div>

            {rightPanelTab === "image" ? (
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[10px] text-muted">
                    Page {activeFolio} · {pageDims.width.toFixed(0)} × {pageDims.height.toFixed(0)} pt
                  </span>
                  <button
                    type="button"
                    onClick={() => setIsModalOpen(true)}
                    className="flex items-center gap-1 rounded border border-rule bg-night px-2 py-0.5 text-[10px] text-brass hover:border-brass cursor-pointer"
                    title="Open Fullscreen View"
                  >
                    <span>⛶ Expand</span>
                  </button>
                </div>

                <div
                  className="relative overflow-hidden rounded border border-rule bg-night shadow-inner cursor-pointer group"
                  onClick={() => setIsModalOpen(true)}
                >
                  <img
                    key={`${documentId}-${activeFolio}`}
                    src={getPageImageUrl(documentId, activeFolio)}
                    alt={`Page ${activeFolio}`}
                    className="w-full object-contain"
                    loading="lazy"
                  />
                  {/* Highlight boxes for all sources on active page */}
                  {passagesForActivePage.map((s) => {
                    const isSelected = s.chunk_id === activeChunkId;
                    return (s.bboxes || []).map((bbox, bIdx) => {
                      const [x0, y0, x1, y1] = bbox;
                      const left = (x0 / pageDims.width) * 100;
                      const top = (y0 / pageDims.height) * 100;
                      const width = ((x1 - x0) / pageDims.width) * 100;
                      const height = ((y1 - y0) / pageDims.height) * 100;
                      return (
                        <div
                          key={`${s.chunk_id}-${bIdx}`}
                          className={`absolute pointer-events-none ${
                            isSelected ? "animate-pulse" : ""
                          }`}
                          style={{
                            left: `${left}%`,
                            top: `${top}%`,
                            width: `${width}%`,
                            height: `${height}%`,
                            border: isSelected ? "2.5px solid #c8a84b" : "1px solid rgba(200,168,75,0.45)",
                            backgroundColor: isSelected ? "rgba(200,168,75,0.22)" : "rgba(200,168,75,0.06)",
                            borderRadius: "2px",
                          }}
                        />
                      );
                    });
                  })}
                </div>
                {passagesForActivePage.length === 0 ? (
                  <p className="text-center text-xs text-muted">
                    No passages cited on this page yet.
                  </p>
                ) : (
                  <p className="text-center text-xs text-muted">
                    Showing {passagesForActivePage.length} cited source{passagesForActivePage.length === 1 ? "" : "s"}. Click image to expand.
                  </p>
                )}
              </div>
            ) : rightPanelTab === "layout" ? (
              <div className="space-y-3">
                {/* Legend & Toggles */}
                <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-rule bg-night p-2 text-[10px]">
                  <div className="flex items-center gap-3">
                    <label className="flex items-center gap-1 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={showBlocks}
                        onChange={(e) => setShowBlocks(e.target.checked)}
                        className="accent-blue-500 rounded h-3 w-3"
                      />
                      <span className="text-blue-400 font-semibold">Text</span>
                    </label>
                    <label className="flex items-center gap-1 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={showFigures}
                        onChange={(e) => setShowFigures(e.target.checked)}
                        className="accent-orange-500 rounded h-3 w-3"
                      />
                      <span className="text-orange-400 font-semibold">Figures</span>
                    </label>
                    <label className="flex items-center gap-1 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={showCitations}
                        onChange={(e) => setShowCitations(e.target.checked)}
                        className="accent-brass rounded h-3 w-3"
                      />
                      <span className="text-brass font-semibold">Citations</span>
                    </label>
                  </div>
                  <button
                    type="button"
                    onClick={() => setIsModalOpen(true)}
                    className="rounded border border-rule px-1.5 py-0.5 text-brass hover:border-brass cursor-pointer"
                  >
                    ⛶ Expand
                  </button>
                </div>

                {/* Annotated interactive overlay */}
                <div
                  className="relative overflow-hidden rounded border border-rule bg-night shadow-inner cursor-pointer"
                  onClick={() => setIsModalOpen(true)}
                >
                  <img
                    key={`layout-${documentId}-${activeFolio}`}
                    src={getPageImageUrl(documentId, activeFolio)}
                    alt={`Layout Page ${activeFolio}`}
                    className="w-full object-contain pointer-events-none"
                    loading="lazy"
                  />

                  {/* Text blocks */}
                  {showBlocks && rawLayout?.blocks?.map((b, idx) => {
                    const [x0, y0, x1, y1] = b.bbox;
                    const left = (x0 / pageDims.width) * 100;
                    const top = (y0 / pageDims.height) * 100;
                    const width = ((x1 - x0) / pageDims.width) * 100;
                    const height = ((y1 - y0) / pageDims.height) * 100;
                    return (
                      <div
                        key={`b-${idx}`}
                        onMouseEnter={(e) => {
                          e.stopPropagation();
                          setHoveredBlockText(b.text);
                        }}
                        onMouseLeave={() => setHoveredBlockText(null)}
                        className="absolute border border-blue-400/60 bg-blue-500/10 hover:bg-blue-500/25 pointer-events-auto"
                        style={{
                          left: `${left}%`,
                          top: `${top}%`,
                          width: `${width}%`,
                          height: `${height}%`,
                        }}
                      />
                    );
                  })}

                  {/* Figures */}
                  {showFigures && rawLayout?.figures?.map((f, idx) => {
                    const [x0, y0, x1, y1] = f.bbox;
                    const left = (x0 / pageDims.width) * 100;
                    const top = (y0 / pageDims.height) * 100;
                    const width = ((x1 - x0) / pageDims.width) * 100;
                    const height = ((y1 - y0) / pageDims.height) * 100;
                    return (
                      <div
                        key={`f-${idx}`}
                        onMouseEnter={(e) => {
                          e.stopPropagation();
                          setHoveredBlockText(f.text || "Figure");
                        }}
                        onMouseLeave={() => setHoveredBlockText(null)}
                        className="absolute border-2 border-orange-500/80 bg-orange-500/15 hover:bg-orange-500/30 pointer-events-auto"
                        style={{
                          left: `${left}%`,
                          top: `${top}%`,
                          width: `${width}%`,
                          height: `${height}%`,
                        }}
                      />
                    );
                  })}

                  {/* Cited Passages on layout tab */}
                  {showCitations && passagesForActivePage.map((s) => {
                    const isSelected = s.chunk_id === activeChunkId;
                    return (s.bboxes || []).map((bbox, bIdx) => {
                      const [x0, y0, x1, y1] = bbox;
                      const left = (x0 / pageDims.width) * 100;
                      const top = (y0 / pageDims.height) * 100;
                      const width = ((x1 - x0) / pageDims.width) * 100;
                      const height = ((y1 - y0) / pageDims.height) * 100;
                      return (
                        <div
                          key={`cit-${s.chunk_id}-${bIdx}`}
                          className={`absolute pointer-events-none ${
                            isSelected ? "animate-pulse" : ""
                          }`}
                          style={{
                            left: `${left}%`,
                            top: `${top}%`,
                            width: `${width}%`,
                            height: `${height}%`,
                            border: isSelected ? "2.5px solid #c8a84b" : "1px solid rgba(200,168,75,0.4)",
                            backgroundColor: isSelected ? "rgba(200,168,75,0.2)" : "rgba(200,168,75,0.06)",
                            borderRadius: "2px",
                          }}
                        />
                      );
                    });
                  })}
                </div>

                {hoveredBlockText && (
                  <div className="rounded border border-rule bg-night p-2 text-[11px] text-parchment line-clamp-3">
                    {hoveredBlockText}
                  </div>
                )}

                <div className="rounded border border-rule bg-night/80 p-2.5 text-[11px] space-y-1 font-sans">
                  <div className="flex justify-between items-center text-muted">
                    <span>Detected Text Blocks:</span>
                    <span className="font-mono font-bold text-parchment">{rawLayout?.blocks?.length ?? 0}</span>
                  </div>
                  <div className="flex justify-between items-center text-muted">
                    <span>Detected Figures:</span>
                    <span className="font-mono font-bold text-parchment">{rawLayout?.figures?.length ?? 0}</span>
                  </div>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                {passagesForActivePage.length === 0 ? (
                  <p className="rounded border border-rule bg-night p-3 text-xs text-muted">
                    No question has retrieved a passage from this page yet. Ask a question, or
                    pick a page marked with a dot.
                  </p>
                ) : (
                  <div className="space-y-3">
                    {passagesForActivePage.map((source) => (
                      <div
                        key={source.chunk_id}
                        className={`rounded border p-3 ${
                          source.chunk_id === activeChunkId
                            ? "border-brass bg-brass/10"
                            : "border-rule bg-night"
                        }`}
                      >
                        <div className="font-mono text-[10px] font-bold uppercase tracking-wider text-brass">
                          {source.chunk_id} · Match {(source.score * 100).toFixed(0)}%
                        </div>
                        <p className="mt-1.5 font-serif text-xs italic leading-relaxed text-parchment/90">
                          {source.text || source.snippet}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </aside>
        </div>
      ) : workspaceTab === "overview" ? (
        <div className="flex-1 space-y-6 overflow-y-auto px-4 py-6 sm:px-8">
          <div className="mx-auto max-w-6xl space-y-6">
            <header className="space-y-3 border-b border-rule pb-4">
              <h2 className="font-serif text-2xl font-medium text-parchment sm:text-3xl">
                Document Overview: {documentTitle}
              </h2>
              <div className="flex flex-wrap gap-4 border-t border-rule pt-3 text-xs text-muted">
                <span className="rounded bg-surface px-2.5 py-1 border border-rule">
                  Total Pages: <strong className="text-parchment font-mono">{pageCount}</strong>
                </span>
                <span className="rounded bg-surface px-2.5 py-1 border border-rule">
                  Questions asked:{" "}
                  <strong className="text-parchment font-mono">{qaList.length}</strong>
                </span>
                <span className="rounded bg-surface px-2.5 py-1 border border-rule">
                  Pages cited:{" "}
                  <strong className="text-verdigris font-mono">{citationCount.size}</strong>
                </span>
                {layoutData && (
                  <span className="rounded bg-surface px-2.5 py-1 border border-rule">
                    Layout Detection:{" "}
                    <strong className="text-brass font-mono">
                      {layoutData.layout_status === "ready" ? "Active (PP-DocLayout-L)" : layoutData.layout_status}
                    </strong>
                  </span>
                )}
              </div>
            </header>

            {/* Layout classification summary breakdown */}
            {layoutCounts.total > 0 && (
              <section className="space-y-4 rounded-lg border border-rule bg-surface p-5 sm:p-6">
                <div className="flex items-center justify-between">
                  <SmallCaps>Page Layout Breakdown (PP-DocLayout-L)</SmallCaps>
                  <span className="text-xs text-muted font-mono">{layoutCounts.total} classified pages</span>
                </div>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <div className="rounded border border-blue-800/40 bg-blue-950/30 p-3.5 space-y-1">
                    <span className="text-xs font-semibold text-blue-400">Text Heavy</span>
                    <div className="font-mono text-2xl font-bold text-parchment">{layoutCounts.text_heavy}</div>
                    <p className="text-[11px] text-muted">Standard narrative paragraphs</p>
                  </div>
                  <div className="rounded border border-emerald-800/40 bg-emerald-950/30 p-3.5 space-y-1">
                    <span className="text-xs font-semibold text-emerald-400">Table Heavy</span>
                    <div className="font-mono text-2xl font-bold text-parchment">{layoutCounts.table}</div>
                    <p className="text-[11px] text-muted">Dominant tabular layouts</p>
                  </div>
                  <div className="rounded border border-purple-800/40 bg-purple-950/30 p-3.5 space-y-1">
                    <span className="text-xs font-semibold text-purple-400">Figure Heavy</span>
                    <div className="font-mono text-2xl font-bold text-parchment">{layoutCounts.figure}</div>
                    <p className="text-[11px] text-muted">Diagrams, charts &amp; plots</p>
                  </div>
                  <div className="rounded border border-amber-800/40 bg-amber-950/30 p-3.5 space-y-1">
                    <span className="text-xs font-semibold text-amber-400">Mixed Layout</span>
                    <div className="font-mono text-2xl font-bold text-parchment">{layoutCounts.mixed}</div>
                    <p className="text-[11px] text-muted">Multi-modal content blocks</p>
                  </div>
                </div>
              </section>
            )}

            <section className="space-y-4 rounded-lg border border-rule bg-surface p-5 sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <SmallCaps>Page Grid — Click Any Page to View</SmallCaps>
                <span className="text-xs text-muted">
                  Badges indicate PP-DocLayout-L classified page layout; dots indicate citations
                </span>
              </div>

              <div className="grid grid-cols-5 gap-2.5 sm:grid-cols-10">
                {pageNumbers.map((pageNumber) => {
                  const pl = pageLayoutMap.get(pageNumber);
                  const st = pl ? LAYOUT_STYLES[pl.page_type] : null;

                  return (
                    <button
                      key={pageNumber}
                      onClick={() => {
                        selectPage(pageNumber);
                        setWorkspaceTab("chat");
                      }}
                      className={`group flex h-16 flex-col items-center justify-between rounded border p-1.5 transition-colors cursor-pointer ${
                        st ? `${st.border} bg-night` : "border-rule bg-night"
                      } hover:border-brass/80`}
                    >
                      <div className="flex w-full items-center justify-between">
                        <span className="font-mono text-[10px] font-medium text-muted group-hover:text-parchment">
                          p.{pageNumber}
                        </span>
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${
                            citationCount.has(pageNumber) ? "bg-brass" : "bg-transparent"
                          }`}
                        />
                      </div>
                      {st ? (
                        <span className={`rounded px-1 py-0.2 text-[8px] font-sans font-bold border ${st.color} ${st.border}`}>
                          {st.badge}
                        </span>
                      ) : (
                        <span className="text-[9px] text-muted/60">—</span>
                      )}
                    </button>
                  );
                })}
              </div>
            </section>

            <section className="space-y-4 rounded-lg border border-rule bg-surface p-5 sm:p-6">
              <SmallCaps>Pages Cited So Far</SmallCaps>

              {citationCount.size === 0 ? (
                <p className="text-xs text-muted">
                  Nothing cited yet. Ask a question in the Questions &amp; Answers tab.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[420px] border-collapse text-left text-xs font-sans">
                    <thead>
                      <tr className="border-b border-rule uppercase text-muted text-[11px] font-semibold">
                        <th className="px-3.5 py-2.5">Page</th>
                        <th className="px-3.5 py-2.5">Cited by</th>
                        <th className="px-3.5 py-2.5 text-right">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-rule">
                      {[...citationCount.entries()]
                        .sort((a, b) => a[0] - b[0])
                        .map(([pageNumber, count]) => (
                          <tr
                            key={pageNumber}
                            className="cursor-pointer hover:bg-raised transition-colors"
                            onClick={() => {
                              selectPage(pageNumber);
                              setWorkspaceTab("chat");
                            }}
                          >
                            <td className="px-3.5 py-3 font-mono font-semibold text-brass">
                              Page {String(pageNumber).padStart(2, "0")}
                            </td>
                            <td className="px-3.5 py-3 text-parchment">
                              {count} question{count === 1 ? "" : "s"}
                            </td>
                            <td className="px-3.5 py-3 text-right text-xs text-brass font-medium hover:underline">
                              View passages →
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <div className="flex flex-wrap gap-3 pt-2">
              <Button variant="secondary" onClick={() => onNavigate("/app")}>
                ← Back to Dashboard
              </Button>
              <Button variant="secondary" onClick={() => onNavigate("/library")}>
                View All Documents
              </Button>
            </div>
          </div>
        </div>
      ) : (
        <div className="flex-1 space-y-6 overflow-y-auto px-4 py-6 sm:px-8">
          <div className="mx-auto max-w-5xl space-y-6">
            <header className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-rule pb-4">
              <div>
                <h2 className="font-serif text-2xl font-medium text-parchment sm:text-3xl">
                  Executive Briefing: {documentTitle}
                </h2>
                <p className="text-xs text-muted mt-1">
                  Synthesized executive summary, key findings, quantitative metrics, and concept flow.
                </p>
              </div>
              <Button
                variant="secondary"
                disabled={isBriefingLoading}
                onClick={() => {
                  setIsBriefingLoading(true);
                  getDocumentBriefing(documentId, true)
                    .then((res) => setBriefingData(res))
                    .catch((err) => console.error(err))
                    .finally(() => setIsBriefingLoading(false));
                }}
              >
                {isBriefingLoading ? "Refreshing…" : "Refresh Briefing ↺"}
              </Button>
            </header>

            {isBriefingLoading ? (
              <div className="space-y-3 py-12 text-center">
                <p className="font-sans text-sm italic text-brass">
                  Generating executive briefing with Gemini…
                </p>
                <div className="mx-auto h-1 max-w-md overflow-hidden rounded bg-night border border-rule">
                  <div className="animate-brass-sweep h-full w-1/3 bg-brass" />
                </div>
              </div>
            ) : briefingData ? (
              <div className="space-y-6">
                <section className="space-y-3">
                  <SmallCaps>Core Summary &amp; Highlights</SmallCaps>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="rounded border border-rule bg-surface p-4 space-y-2">
                      <span className="text-xs font-semibold uppercase tracking-wider text-brass font-mono">Problem Statement</span>
                      <p className="text-sm text-parchment/90 leading-relaxed">{briefingData.tldr.problem}</p>
                    </div>
                    <div className="rounded border border-rule bg-surface p-4 space-y-2">
                      <span className="text-xs font-semibold uppercase tracking-wider text-brass font-mono">Methodology</span>
                      <p className="text-sm text-parchment/90 leading-relaxed">{briefingData.tldr.methodology}</p>
                    </div>
                    <div className="rounded border border-rule bg-surface p-4 space-y-2">
                      <span className="text-xs font-semibold uppercase tracking-wider text-emerald-400 font-mono">Key Findings</span>
                      <p className="text-sm text-parchment/90 leading-relaxed">{briefingData.tldr.key_findings}</p>
                    </div>
                    <div className="rounded border border-rule bg-surface p-4 space-y-2">
                      <span className="text-xs font-semibold uppercase tracking-wider text-amber-400 font-mono">Limitations &amp; Future Work</span>
                      <p className="text-sm text-parchment/90 leading-relaxed">{briefingData.tldr.limitations || "None explicitly stated."}</p>
                    </div>
                  </div>
                </section>

                {briefingData.metrics && briefingData.metrics.length > 0 && (
                  <section className="space-y-3">
                    <SmallCaps>Key Quantitative Metrics</SmallCaps>
                    <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-3">
                      {briefingData.metrics.map((m, idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => {
                            selectPage(m.page);
                            setWorkspaceTab("chat");
                          }}
                          className="rounded border border-rule bg-surface p-3 text-left transition hover:border-brass/70 hover:bg-raised/70 cursor-pointer"
                        >
                          <span className="block text-[11px] text-muted truncate">{m.label}</span>
                          <span className="block font-mono text-lg font-bold text-parchment mt-0.5">{m.value}</span>
                          <span className="block text-[10px] text-brass mt-1">Page {m.page} →</span>
                        </button>
                      ))}
                    </div>
                  </section>
                )}

                {briefingData.mermaid && (
                  <section className="space-y-3 rounded-lg border border-rule bg-surface p-4">
                    <SmallCaps>Document Workflow / Architecture Diagram</SmallCaps>
                    <div className="rounded border border-rule bg-night overflow-hidden">
                      <MermaidRenderer chart={briefingData.mermaid} />
                    </div>
                  </section>
                )}

                {briefingData.suggested_questions && briefingData.suggested_questions.length > 0 && (
                  <section className="space-y-3">
                    <SmallCaps>Suggested Inquiries</SmallCaps>
                    <div className="flex flex-wrap gap-2">
                      {briefingData.suggested_questions.map((q, idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => {
                            setQueryInput(q);
                            setWorkspaceTab("chat");
                          }}
                          className="rounded-full border border-rule bg-surface px-3 py-1.5 text-xs text-parchment transition hover:border-brass hover:text-brass cursor-pointer"
                        >
                          {q} ↗
                        </button>
                      ))}
                    </div>
                  </section>
                )}
              </div>
            ) : (
              <div className="rounded border border-rule bg-surface p-6 text-center text-sm text-muted">
                No briefing available. Click "Refresh Briefing" above to generate.
              </div>
            )}
          </div>
        </div>
      )}

      {/* Fullscreen Page Viewer Modal */}
      <FullScreenPageModal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        documentId={documentId}
        currentPage={activeFolio}
        totalPageCount={pageCount}
        onPageChange={(p) => setActiveFolio(p)}
        pageDims={pageDims}
        activeSourceChunkId={activeChunkId}
        onSelectSource={(s) => showSource(s)}
        sourcesOnCurrentPage={passagesForActivePage}
        annotatedMode={rightPanelTab === "layout"}
        blocks={rawLayout?.blocks ?? []}
        figures={rawLayout?.figures ?? []}
        showBlocks={showBlocks}
        showFigures={showFigures}
        showCitations={showCitations}
      />
    </section>
  );
}
