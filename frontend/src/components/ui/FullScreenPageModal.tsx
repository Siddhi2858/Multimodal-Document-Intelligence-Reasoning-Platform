import { useEffect, useState, useCallback } from "react";
import { getPageImageUrl } from "../../api/client";
import type { QuestionSource } from "../../types/qa";

interface FullScreenPageModalProps {
  isOpen: boolean;
  onClose: () => void;
  documentId: string;
  currentPage: number;
  totalPageCount: number;
  onPageChange: (newPage: number) => void;
  pageDims: { width: number; height: number };
  activeSourceChunkId: string | null;
  onSelectSource: (source: QuestionSource) => void;
  sourcesOnCurrentPage: QuestionSource[];
  // For annotated overlay mode
  annotatedMode?: boolean;
  blocks?: Array<{ bbox: [number, number, number, number]; text: string }>;
  figures?: Array<{ bbox: [number, number, number, number]; text: string }>;
  showBlocks?: boolean;
  showFigures?: boolean;
  showCitations?: boolean;
}

export function FullScreenPageModal({
  isOpen,
  onClose,
  documentId,
  currentPage,
  totalPageCount,
  onPageChange,
  pageDims,
  activeSourceChunkId,
  onSelectSource,
  sourcesOnCurrentPage,
  annotatedMode = false,
  blocks = [],
  figures = [],
  showBlocks = true,
  showFigures = true,
  showCitations = true,
}: FullScreenPageModalProps) {
  const [scale, setScale] = useState(1.0);
  const [position, setPosition] = useState({ x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 });
  const [hoveredText, setHoveredText] = useState<string | null>(null);

  // Reset zoom & pan on page change or open
  useEffect(() => {
    if (isOpen) {
      setScale(1.0);
      setPosition({ x: 0, y: 0 });
      setHoveredText(null);
    }
  }, [isOpen, currentPage]);

  // Lock body scroll
  useEffect(() => {
    if (isOpen) {
      document.body.style.overflow = "hidden";
    } else {
      document.body.style.overflow = "";
    }
    return () => {
      document.body.style.overflow = "";
    };
  }, [isOpen]);

  const handleZoomIn = useCallback(() => {
    setScale((prev) => Math.min(3.0, prev + 0.25));
  }, []);

  const handleZoomOut = useCallback(() => {
    setScale((prev) => Math.max(0.5, prev - 0.25));
  }, []);

  const handleResetZoom = useCallback(() => {
    setScale(1.0);
    setPosition({ x: 0, y: 0 });
  }, []);

  const handlePrevPage = useCallback(() => {
    if (currentPage > 1) onPageChange(currentPage - 1);
  }, [currentPage, onPageChange]);

  const handleNextPage = useCallback(() => {
    if (currentPage < totalPageCount) onPageChange(currentPage + 1);
  }, [currentPage, totalPageCount, onPageChange]);

  // Keyboard navigation & zoom shortcuts
  useEffect(() => {
    if (!isOpen) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      } else if (e.key === "ArrowLeft") {
        handlePrevPage();
      } else if (e.key === "ArrowRight") {
        handleNextPage();
      } else if (e.key === "+" || e.key === "=") {
        handleZoomIn();
      } else if (e.key === "-" || e.key === "_") {
        handleZoomOut();
      } else if (e.key === "0") {
        handleResetZoom();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose, handlePrevPage, handleNextPage, handleZoomIn, handleZoomOut, handleResetZoom]);

  // Wheel zoom
  const handleWheel = (e: React.WheelEvent) => {
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      const delta = e.deltaY > 0 ? -0.15 : 0.15;
      setScale((prev) => Math.min(3.0, Math.max(0.5, prev + delta)));
    }
  };

  // Drag to pan when zoomed
  const handleMouseDown = (e: React.MouseEvent) => {
    if (scale > 1.0) {
      setIsDragging(true);
      setDragStart({ x: e.clientX - position.x, y: e.clientY - position.y });
    }
  };

  const handleMouseMove = (e: React.MouseEvent) => {
    if (isDragging) {
      setPosition({ x: e.clientX - dragStart.x, y: e.clientY - dragStart.y });
    }
  };

  const handleMouseUp = () => {
    setIsDragging(false);
  };

  if (!isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex flex-col bg-black/90 backdrop-blur-xs select-none"
      onClick={onClose}
    >
      {/* Top Controls Bar */}
      <div
        className="flex shrink-0 items-center justify-between border-b border-rule bg-night/95 px-6 py-3"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3">
          <span className="font-mono text-sm font-bold text-brass">
            Page {currentPage} / {totalPageCount}
          </span>
          <div className="flex items-center gap-1 border-l border-rule pl-3">
            <button
              type="button"
              onClick={handlePrevPage}
              disabled={currentPage <= 1}
              className="rounded px-2.5 py-1 text-xs font-semibold text-parchment hover:bg-raised disabled:opacity-30 cursor-pointer"
              title="Previous Page (←)"
            >
              ◀ Prev
            </button>
            <button
              type="button"
              onClick={handleNextPage}
              disabled={currentPage >= totalPageCount}
              className="rounded px-2.5 py-1 text-xs font-semibold text-parchment hover:bg-raised disabled:opacity-30 cursor-pointer"
              title="Next Page (→)"
            >
              Next ▶
            </button>
          </div>
        </div>

        {/* Zoom Controls */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleZoomOut}
            className="rounded border border-rule bg-surface px-2.5 py-1 text-xs text-parchment hover:border-brass cursor-pointer"
            title="Zoom Out (-)"
          >
            －
          </button>
          <span className="font-mono text-xs text-muted w-12 text-center">
            {Math.round(scale * 100)}%
          </span>
          <button
            type="button"
            onClick={handleZoomIn}
            className="rounded border border-rule bg-surface px-2.5 py-1 text-xs text-parchment hover:border-brass cursor-pointer"
            title="Zoom In (+)"
          >
            ＋
          </button>
          <button
            type="button"
            onClick={handleResetZoom}
            className="rounded border border-rule bg-surface px-2.5 py-1 text-xs text-muted hover:text-parchment cursor-pointer"
            title="Reset Zoom (0)"
          >
            Reset
          </button>
        </div>

        <button
          type="button"
          onClick={onClose}
          className="rounded border border-rule bg-surface px-3 py-1 text-xs font-bold text-parchment hover:border-brass hover:text-brass cursor-pointer"
        >
          Close ✕
        </button>
      </div>

      {/* Sources Chips Bar */}
      {sourcesOnCurrentPage.length > 0 && (
        <div
          className="flex shrink-0 items-center gap-2 border-b border-rule bg-surface/80 px-6 py-2 overflow-x-auto"
          onClick={(e) => e.stopPropagation()}
        >
          <span className="text-[11px] font-sans uppercase tracking-wider text-muted font-semibold">
            Sources on page:
          </span>
          {sourcesOnCurrentPage.map((s, idx) => {
            const isSelected = s.chunk_id === activeSourceChunkId;
            return (
              <button
                key={s.chunk_id}
                type="button"
                onClick={() => onSelectSource(s)}
                className={`rounded-full px-3 py-0.5 text-xs font-mono transition-all cursor-pointer ${
                  isSelected
                    ? "border border-brass bg-brass text-night font-bold shadow-xs"
                    : "border border-rule bg-night text-parchment hover:border-brass/60"
                }`}
              >
                [{idx + 1}] {s.chunk_id}
              </button>
            );
          })}
        </div>
      )}

      {/* Main Viewport */}
      <div
        className="flex-1 overflow-hidden flex items-center justify-center p-4 relative"
        onWheel={handleWheel}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        style={{ cursor: scale > 1.0 ? (isDragging ? "grabbing" : "grab") : "default" }}
      >
        <div
          className="relative max-h-full transition-transform duration-75 origin-center"
          style={{
            transform: `translate(${position.x}px, ${position.y}px) scale(${scale})`,
          }}
          onClick={(e) => e.stopPropagation()}
        >
          <img
            key={`${documentId}-${currentPage}`}
            src={getPageImageUrl(documentId, currentPage, 3)}
            alt={`Page ${currentPage}`}
            className="max-h-[82vh] w-auto object-contain rounded shadow-2xl pointer-events-none"
            draggable={false}
          />

          {/* Annotated Mode Blocks & Figures */}
          {annotatedMode && showBlocks && blocks.map((b, idx) => {
            const [x0, y0, x1, y1] = b.bbox;
            const left = (x0 / pageDims.width) * 100;
            const top = (y0 / pageDims.height) * 100;
            const width = ((x1 - x0) / pageDims.width) * 100;
            const height = ((y1 - y0) / pageDims.height) * 100;
            return (
              <div
                key={`blk-${idx}`}
                onMouseEnter={() => setHoveredText(b.text)}
                onMouseLeave={() => setHoveredText(null)}
                className="absolute border border-blue-400/70 bg-blue-500/10 hover:bg-blue-500/30 transition-colors pointer-events-auto"
                style={{
                  left: `${left}%`,
                  top: `${top}%`,
                  width: `${width}%`,
                  height: `${height}%`,
                }}
              />
            );
          })}

          {annotatedMode && showFigures && figures.map((f, idx) => {
            const [x0, y0, x1, y1] = f.bbox;
            const left = (x0 / pageDims.width) * 100;
            const top = (y0 / pageDims.height) * 100;
            const width = ((x1 - x0) / pageDims.width) * 100;
            const height = ((y1 - y0) / pageDims.height) * 100;
            return (
              <div
                key={`fig-${idx}`}
                onMouseEnter={() => setHoveredText(f.text || "Figure")}
                onMouseLeave={() => setHoveredText(null)}
                className="absolute border-2 border-orange-500/80 bg-orange-500/15 hover:bg-orange-500/35 transition-colors pointer-events-auto"
                style={{
                  left: `${left}%`,
                  top: `${top}%`,
                  width: `${width}%`,
                  height: `${height}%`,
                }}
              />
            );
          })}

          {/* Cited Passages Bboxes */}
          {(!annotatedMode || showCitations) && sourcesOnCurrentPage.map((s) => {
            const isSelected = s.chunk_id === activeSourceChunkId;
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
                    border: isSelected ? "3px solid #c8a84b" : "1.5px solid rgba(200,168,75,0.45)",
                    backgroundColor: isSelected ? "rgba(200,168,75,0.24)" : "rgba(200,168,75,0.08)",
                    borderRadius: "2px",
                  }}
                />
              );
            });
          })}
        </div>

        {/* Hovered Tooltip */}
        {hoveredText && (
          <div className="absolute bottom-6 left-1/2 -translate-x-1/2 max-w-lg rounded border border-rule bg-night/95 p-3 text-xs text-parchment shadow-xl pointer-events-none line-clamp-3">
            {hoveredText}
          </div>
        )}
      </div>
    </div>
  );
}
