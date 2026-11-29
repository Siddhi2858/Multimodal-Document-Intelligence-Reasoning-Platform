import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import SmallCaps from "../components/ui/SmallCaps";
import StatusBadge from "../components/ui/StatusBadge";
import Button from "../components/ui/Button";
import { compareDocuments, type CompareResponse } from "../api/client";
import type { DocumentRecord } from "../types/document";

interface LibraryPageProps {
  documents: DocumentRecord[];
  documentsStatus: "loading" | "ready" | "error";
  documentsError: string;
  onSelectDocument: (document: DocumentRecord) => void;
  onBackDesk: () => void;
}

export function LibraryPage({
  documents,
  documentsStatus,
  documentsError,
  onSelectDocument,
  onBackDesk,
}: LibraryPageProps) {
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [isComparing, setIsComparing] = useState(false);
  const [compareQuestion, setCompareQuestion] = useState("");
  const [compareResult, setCompareResult] = useState<CompareResponse | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [showSources, setShowSources] = useState(false);

  const toggleSelect = (docId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(docId)) next.delete(docId);
      else {
        if (next.size >= 3) return next;
        next.add(docId);
      }
      return next;
    });
  };

  const handleStartCompare = () => {
    setIsComparing(true);
    setCompareResult(null);
    setCompareError(null);
  };

  const handleRunCompare = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!compareQuestion.trim() || compareLoading) return;
    setCompareLoading(true);
    setCompareError(null);
    try {
      const res = await compareDocuments(Array.from(selectedIds), compareQuestion.trim());
      setCompareResult(res);
    } catch (err: any) {
      setCompareError(err?.message || "Failed to run document comparison.");
    } finally {
      setCompareLoading(false);
    }
  };

  return (
    <main className="mx-auto max-w-5xl space-y-8 px-4 py-8 sm:px-6 sm:py-10">
      <header className="flex flex-col justify-between gap-4 border-b border-rule pb-4 sm:flex-row sm:items-baseline">
        <div>
          <SmallCaps>Repository</SmallCaps>
          <h1 className="mt-1 font-serif text-3xl font-medium text-parchment sm:text-4xl">
            Document Library
          </h1>
          <p className="mt-1 text-xs text-muted">
            Select 2 to 3 documents to compare methodologies, results, and metrics side-by-side.
          </p>
        </div>

        <div className="flex items-center gap-3">
          {selectedIds.size >= 2 && !isComparing && (
            <Button variant="primary" onClick={handleStartCompare}>
              Compare Selected ({selectedIds.size})
            </Button>
          )}
          <button
            onClick={onBackDesk}
            className="self-start text-xs text-brass hover:underline cursor-pointer font-medium"
          >
            ← Back to Dashboard
          </button>
        </div>
      </header>

      {/* Comparison View */}
      {isComparing && (
        <section className="space-y-6 rounded-lg border border-brass/40 bg-surface p-6 shadow-md">
          <div className="flex items-center justify-between border-b border-rule pb-3">
            <div>
              <SmallCaps>Cross-Document Comparative Analysis</SmallCaps>
              <h2 className="font-serif text-xl font-medium text-parchment">
                Comparing {selectedIds.size} Documents
              </h2>
            </div>
            <Button variant="secondary" onClick={() => setIsComparing(false)}>
              Close Comparison ✕
            </Button>
          </div>

          <form onSubmit={handleRunCompare} className="flex gap-3">
            <input
              type="text"
              value={compareQuestion}
              onChange={(e) => setCompareQuestion(e.target.value)}
              placeholder="e.g. Compare the models, datasets, accuracy results, and limitations..."
              className="flex-1 rounded border border-rule bg-night px-4 py-2 text-sm text-parchment focus:border-brass focus:outline-none"
              disabled={compareLoading}
            />
            <Button type="submit" variant="primary" disabled={compareLoading || !compareQuestion.trim()}>
              {compareLoading ? "Analyzing…" : "Compare"}
            </Button>
          </form>

          {compareError && (
            <div className="rounded border border-ember/40 bg-ember/10 p-4 text-xs text-ember">
              {compareError}
            </div>
          )}

          {compareLoading && (
            <div className="space-y-3 py-6 text-center">
              <p className="font-sans text-sm italic text-brass">
                Retrieving passages from {selectedIds.size} documents and synthesizing comparison...
              </p>
              <div className="mx-auto h-1 max-w-md overflow-hidden rounded bg-night border border-rule">
                <div className="animate-brass-sweep h-full w-1/3 bg-brass" />
              </div>
            </div>
          )}

          {compareResult && (
            <div className="space-y-6 pt-2">
              <div className="markdown-prose space-y-4 text-sm text-parchment/90 leading-relaxed overflow-x-auto">
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  components={{
                    table: ({ ...props }) => (
                      <table className="w-full border-collapse border border-rule text-left text-xs my-4" {...props} />
                    ),
                    thead: ({ ...props }) => <thead className="bg-night border-b border-rule font-mono uppercase text-muted text-[11px]" {...props} />,
                    th: ({ ...props }) => <th className="border border-rule px-3 py-2 font-semibold text-brass" {...props} />,
                    td: ({ ...props }) => <td className="border border-rule px-3 py-2" {...props} />,
                  }}
                >
                  {compareResult.answer}
                </ReactMarkdown>
              </div>

              {/* Collapsible sources */}
              <div className="border-t border-rule pt-4">
                <button
                  type="button"
                  onClick={() => setShowSources(!showSources)}
                  className="text-xs font-mono text-brass hover:underline cursor-pointer"
                >
                  {showSources ? "Hide Cited Passages ▲" : "Inspect Cited Passages by Document ▼"}
                </button>
                {showSources && (
                  <div className="mt-4 space-y-4">
                    {Object.entries(compareResult.sources).map(([docId, sources]) => (
                      <div key={docId} className="rounded border border-rule bg-night/80 p-3 space-y-2">
                        <span className="font-mono text-xs font-bold text-brass uppercase">
                          Document: {docId} ({sources.length} passages retrieved)
                        </span>
                        <div className="space-y-2">
                          {sources.map((s, idx) => (
                            <div key={idx} className="border-l-2 border-brass/50 pl-3 text-xs font-serif italic text-muted">
                              <span className="font-mono not-italic text-parchment mr-2">[Page {s.page_number}]</span>
                              {s.text}
                            </div>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </section>
      )}

      {documents.length === 0 ? (
        <div className="rounded-lg border border-rule bg-surface p-8 text-center text-sm text-muted">
          {documentsStatus === "loading" && "Loading documents…"}
          {documentsStatus === "error" && (
            <span className="text-ember">{documentsError}</span>
          )}
          {documentsStatus === "ready" &&
            "No documents yet. Upload a PDF from the Dashboard to get started."}
        </div>
      ) : (
        <div className="divide-y divide-rule rounded-lg border border-rule bg-surface overflow-hidden">
          {documents.map((document, index) => {
            const isSelected = selectedIds.has(document.document_id);
            return (
              <div
                key={document.document_id}
                onClick={() => onSelectDocument(document)}
                className={`group flex w-full flex-col justify-between gap-4 p-5 text-left transition-colors hover:bg-raised/70 md:flex-row md:items-center cursor-pointer ${
                  isSelected ? "bg-raised/40" : ""
                }`}
              >
                <div className="flex items-start gap-4 min-w-0">
                  <input
                    type="checkbox"
                    checked={isSelected}
                    onChange={() => {}}
                    onClick={(e) => toggleSelect(document.document_id, e)}
                    className="mt-1 h-4 w-4 rounded border-rule text-brass accent-brass cursor-pointer"
                    title="Select to compare"
                  />
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-start gap-3">
                      <span className="shrink-0 font-mono text-xs font-bold text-brass rounded border border-brass/40 bg-brass/10 px-1.5 py-0.5">
                        {String(index + 1).padStart(2, "0")}
                      </span>
                      <h2 className="font-sans text-base font-semibold text-parchment group-hover:text-brass transition-colors">
                        {document.title}
                      </h2>
                    </div>

                    <p className="pl-9 font-sans text-xs text-muted">
                      {document.filename} · <span className="text-muted/80">{document.classification}</span>
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-4 pl-9 text-xs font-sans md:pl-0">
                  <span className="font-mono text-muted">{document.page_count} pages</span>
                  <span className="text-muted/70">{document.created_at}</span>
                  <StatusBadge status={document.processing_status} />
                  <span className="text-brass font-medium group-hover:underline">
                    Open Document →
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <p className="font-sans text-xs text-muted/70 text-center">
        Select 2 or 3 documents using checkboxes to run side-by-side comparative queries.
      </p>
    </main>
  );
}
