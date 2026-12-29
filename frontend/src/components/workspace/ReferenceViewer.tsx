"use client";
/* eslint-disable react-hooks/set-state-in-effect */

import { useState, useRef, useEffect, useCallback } from "react";
import { Icon } from "@/components/ui";
import { Btn } from "@/components/ui";
import { Document, Page, pdfjs } from "react-pdf";
import { apiRequestBlob, ApiError } from "@/lib/api";

// Use the legacy worker build supported by the installed PDF.js version.
// This module is loaded only through next/dynamic({ ssr: false }).
pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/legacy/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

export type ReferenceSource = {
  source_number: number;
  document_id: string;
  document_name: string;
  chunk_id?: string | null;
  chunk_index?: number | null;
  section_title?: string | null;
  page_number?: number | null;
  source_text?: string | null;
  score?: number | null;
};

interface ReferenceViewerProps {
  open: boolean;
  onClose: () => void;
  source: ReferenceSource | null;
  token: string | null;
}

// Common academic/technical terms to subtly emphasize when they appear
// verbatim in the source passage. No content is invented or altered.
const EMPHASIS_TERMS = [
  "Deep Work Hypothesis",
  "focused concentration",
  "valuable results",
  "theoretical computer scientist",
  "doctoral training",
  "academic productivity",
];

function emphasizeTerms(text: string): React.ReactNode {
  const remaining = text;
  const parts: React.ReactNode[] = [];

  // Find the earliest match among all terms, case-insensitive.
  let match: { term: string; index: number } | null = null;
  for (const term of EMPHASIS_TERMS) {
    const index = remaining.toLowerCase().indexOf(term.toLowerCase());
    if (index !== -1 && (match === null || index < match.index)) {
      match = { term, index };
    }
  }

  if (!match) {
    return text;
  }

  const before = remaining.slice(0, match.index);
  const matched = remaining.slice(
    match.index,
    match.index + match.term.length,
  );
  const after = remaining.slice(match.index + match.term.length);

  if (before) parts.push(before);
  parts.push(<strong key="emph">{matched}</strong>);
  if (after) parts.push(emphasizeTerms(after));

  return parts;
}

export default function ReferenceViewer({
  open,
  onClose,
  source,
  token,
}: ReferenceViewerProps) {
  const documentId = source?.document_id;
  const [pageNumber, setPageNumber] = useState(1);
  const [totalPages, setTotalPages] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [passageExpanded, setPassageExpanded] = useState(false);
  const documentRef = useRef<{ numPages: number } | null>(null);
  const loadedDocRef = useRef<string | null>(null);

  const loadDocument = useCallback(async () => {
    if (!documentId || !token) return;
    setLoading(true);
    setError(null);
    try {
      const blob = await apiRequestBlob(
        `/documents/${documentId}/download`,
        { token },
      );
      const url = URL.createObjectURL(blob);
      setBlobUrl((previousUrl) => {
        if (previousUrl) URL.revokeObjectURL(previousUrl);
        return url;
      });
      loadedDocRef.current = documentId;
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message || "Unable to load document preview.");
      } else if (err instanceof Error) {
        setError(err.message || "Unable to load document preview.");
      } else {
        setError("Unable to load document preview.");
      }
    } finally {
      setLoading(false);
    }
  }, [documentId, token]);

  // Load the PDF when the viewer opens or the document changes. Keep the
  // component mounted at all times (hidden via CSS when closed) so that
  // opening/closing does not unmount/remount PDF.js and cause blinking.
  useEffect(() => {
    if (!open || !documentId) return;

    // Skip re-download when the same document is already loaded.
    if (
      loadedDocRef.current === documentId &&
      blobUrl !== null &&
      totalPages > 0
    ) {
      return;
    }

    void loadDocument();
  }, [open, documentId, loadDocument, blobUrl, totalPages]);

  // Jump to the source's page when the source or PDF changes.
  useEffect(() => {
    if (!open || !source) return;

    const page = source.page_number ?? 1;
    if (page > 0) {
      setPageNumber((current) =>
        Math.min(Math.max(page, 1), totalPages || current),
      );
    } else {
      setPageNumber(1);
    }
  }, [open, source, totalPages]);

  const onDocumentLoadSuccess = useCallback(
    (pdf: { numPages: number }) => {
      setTotalPages(pdf.numPages);
      documentRef.current = pdf;
      if (source?.page_number != null && source.page_number > 0) {
        setPageNumber(Math.min(source.page_number, pdf.numPages));
      } else {
        setPageNumber(1);
      }
    },
    [source],
  );

  const onDocumentLoadError = useCallback(
    (loadError: Error) => {
      setTotalPages(0);
      setError(loadError.message || "Unable to render PDF.");
    },
    [],
  );

  const goToPreviousPage = () => {
    setPageNumber((current) => (current > 1 ? current - 1 : current));
  };

  const goToNextPage = () => {
    setPageNumber((current) =>
      current < totalPages ? current + 1 : current,
    );
  };

  // Always keep the viewer mounted; hide it with CSS when closed to avoid
  // unmount/remount cycles that blink the screen and reset PDF.js.
  const viewerClasses = `fixed inset-0 z-60 flex flex-col max-w-full ${
    !open ? "hidden" : ""
  }`;

  const hasPassage = Boolean(source?.source_text);

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-sm"
          onClick={onClose}
          aria-hidden="true"
        />
      )}
      <div
        className={viewerClasses}
        role="dialog"
        aria-modal={open}
        aria-label="Document reference viewer"
      >
        <div className="flex-1 flex flex-col overflow-hidden border-l border-slate-200 bg-white shadow-2xl">
          <header className="flex items-center justify-between px-5 py-4 border-b border-slate-100 bg-slate-50 shrink-0">
            <div className="flex items-center gap-2">
              <Icon name="doc" className="h-5 w-5 text-slate-500 shrink-0" />
              <div>
                <h2 className="text-sm font-semibold text-slate-900 truncate">
                  {source?.document_name ?? "Document"}
                </h2>
                <p className="text-xs text-slate-500 truncate">
                  {source?.page_number != null
                    ? `Page ${source.page_number}`
                    : "No page specified"}
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <Btn
                icon="download"
                onClick={() => {
                  if (source && blobUrl) {
                    window.open(blobUrl, "_blank");
                  }
                }}
                disabled={!blobUrl || loading}
                title="Open document in new tab"
              >
                Open document
              </Btn>
              <button
                type="button"
                onClick={onClose}
                className="grid h-7 w-7 shrink-0 place-items-center rounded-full text-slate-500 hover:bg-slate-100"
                aria-label="Close reference viewer"
              >
                <Icon name="x" className="h-4 w-4" />
              </button>
            </div>
          </header>

          <div className="flex-1 min-h-0 flex overflow-hidden">
            {/* LEFT/MAIN: PDF document viewer (approx. 70%) */}
            <div className="flex-1 min-w-0 flex flex-col overflow-hidden relative bg-white">
              <div className="flex-1 min-h-0 overflow-auto relative">
                {loading ? (
                  <div className="absolute inset-0 flex items-center justify-center bg-white/60">
                    <p className="text-sm text-slate-500">
                      Loading document…
                    </p>
                  </div>
                ) : error ? (
                  <div className="absolute inset-0 flex flex-col items-center justify-center p-6 text-center">
                    <Icon name="doc" className="h-12 w-12 text-slate-300 mb-2" />
                    <p className="text-sm text-slate-500 mb-2">{error}</p>
                    <Btn
                      onClick={() => {
                        setError(null);
                        void loadDocument();
                      }}
                    >
                      Retry
                    </Btn>
                  </div>
                ) : !blobUrl ? (
                  <div className="absolute inset-0 flex items-center justify-center">
                    <p className="text-sm text-slate-400">
                      No document loaded.
                    </p>
                  </div>
                ) : (
                  <>
                    <Document
                      file={blobUrl}
                      onLoadSuccess={onDocumentLoadSuccess}
                      onLoadError={onDocumentLoadError}
                      loading={
                        <p className="p-6 text-center text-sm text-slate-500">
                          Rendering PDF…
                        </p>
                      }
                    >
                      {totalPages > 0 &&
                        pageNumber >= 1 &&
                        pageNumber <= totalPages && (
                          <Page
                            pageNumber={pageNumber}
                            renderTextLayer
                            renderAnnotationLayer
                            className="mx-auto my-4 max-w-full"
                          />
                        )}
                    </Document>
                  </>
                )}
              </div>

              {/* Compact Retrieved Passage (collapsible) */}
              {hasPassage && (
                <div
                  className="border-t border-slate-200 bg-slate-50 shrink-0"
                >
                  <button
                    onClick={() => setPassageExpanded((p) => !p)}
                    className="flex w-full items-center justify-between px-4 py-2 text-left"
                    aria-label={passageExpanded ? "Collapse retrieved passage" : "Expand retrieved passage"}
                  >
                    <span className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                      <span>Retrieved passage</span>
                      <span className="ml-auto text-slate-400">
                        {passageExpanded ? "Collapse" : "Expand"}
                      </span>
                    </span>
                    <Icon
                      name="down"
                      className={`h-3 w-3 text-slate-400 ${
                        passageExpanded ? "rotate-180" : ""
                      }`}
                    />
                  </button>
                  {passageExpanded && (
                    <div className="p-3 max-h-48 overflow-y-auto">
                      <blockquote className="rounded-lg border-l-3 border-blue-500 bg-blue-50/50 p-2.5 text-xs leading-relaxed text-slate-700">
                        <p className="mb-1 font-medium text-blue-700">
                          Source passage
                        </p>
                        {emphasizeTerms(source!.source_text!)}
                      </blockquote>
                    </div>
                  )}
                </div>
              )}

              {/* Page navigation */}
              <footer className="px-4 py-2 border-t border-slate-200 bg-white shrink-0 flex items-center justify-between gap-4">
                <div className="flex items-center gap-2 text-xs text-slate-500">
                  <span>{pageNumber}</span>
                  <span> of </span>
                  <span>{totalPages}</span>
                </div>
                <div className="flex items-center gap-2">
                  <Btn
                    icon="right"
                    className="rotate-180"
                    onClick={goToPreviousPage}
                    disabled={pageNumber <= 1 || loading || totalPages === 0}
                  />
                  <Btn
                    icon="right"
                    onClick={goToNextPage}
                    disabled={
                      pageNumber >= totalPages ||
                      loading ||
                      totalPages === 0
                    }
                  />
                </div>
              </footer>
            </div>

            {/* RIGHT/SIDE: Section Content Viewer (approx. 30%) */}
            <div className="w-96 min-w-0 flex flex-col border-l border-slate-200 bg-white overflow-hidden">
              {/* Section header - fixed */}
              <div className="p-4 border-b border-slate-100 shrink-0 bg-white">
                <h3 className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-3">
                  Section Content
                </h3>
                {!source ? (
                  <div className="flex flex-col items-center justify-center h-48 text-slate-400 text-sm">
                    No source selected.
                  </div>
                ) : (
                  <div className="overflow-y-auto">
                    {source.section_title ? (
                      <>
                        <h4 className="text-sm font-medium text-slate-900 mb-2 leading-tight">
                          {source.section_title}
                        </h4>
                        <p className="text-xs text-slate-500 mb-4">
                          {source.document_name}{" "}
                          {source.page_number != null && (
                            <>
                              <span className="text-slate-400"> — </span>
                              Page {source.page_number}
                            </>
                          )}
                        </p>
                        {source.source_text ? (
                          <div className="rounded-lg border border-slate-200 bg-white p-3 text-sm leading-relaxed text-slate-700">
                            {emphasizeTerms(source.source_text)}
                          </div>
                        ) : (
                          <div className="h-24 flex items-center justify-center">
                            <p className="text-xs text-slate-400">
                              No passage text available.
                            </p>
                          </div>
                        )}
                      </>
                    ) : (
                      <>
                        <p className="text-xs text-slate-400 mb-3">
                          No section heading available
                        </p>
                        <p className="text-xs text-slate-500 mb-3">
                          {source.document_name}{" "}
                          {source.page_number != null && (
                            <>
                              <span className="text-slate-400"> — </span>
                              Page {source.page_number}
                            </>
                          )}
                        </p>
                        {source.source_text ? (
                          <div className="rounded-lg border border-slate-200 bg-white p-3 text-sm leading-relaxed text-slate-700">
                            {emphasizeTerms(source.source_text)}
                          </div>
                        ) : (
                          <div className="h-24 flex items-center justify-center">
                            <p className="text-xs text-slate-400">
                              No passage text available.
                            </p>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
