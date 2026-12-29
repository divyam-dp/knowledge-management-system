"use client";

import ReactMarkdown from "react-markdown";
import dynamic from "next/dynamic";
import { useCallback, useMemo, useState } from "react";
import { Icon } from "@/components/ui";
import { apiRequest } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type {
  AssistantAskResponse,
  AssistantSourceDto,
} from "@/lib/types";

const ReferenceViewer = dynamic(
  () => import("@/components/workspace/ReferenceViewer"),
  { ssr: false },
);

interface Msg {
  role: "user" | "ai";
  text: string;
  sources?: AssistantSourceDto[];
}

const STARTERS = [
  ["Leave policy", "What is our leave policy?"],
  ["Security", "Summarize the security handbook"],
  ["Budget", "Where is the Q4 budget?"],
];

// Regex to match [Source N] citations in the AI response text.
const SOURCE_CITATION_RE = /\[Source (\d+)\]/g;

export default function Assistant() {
  const { token } = useAuth();

  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Reference viewer state
  const [refViewerOpen, setRefViewerOpen] = useState(false);
  const [selectedSource, setSelectedSource] = useState<AssistantSourceDto | null>(null);

  // Sources sidebar state (collapsed by default).
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const ask = async (text: string) => {
    const query = text.trim();

    if (!query || busy) return;

    if (!token) {
      setError("Your session has expired. Please sign in again.");
      return;
    }

    setMsgs((current) => [
      ...current,
      { role: "user", text: query },
    ]);

    setQ("");
    setError("");
    setBusy(true);

    try {
      const response = await apiRequest<AssistantAskResponse>(
        "/assistant/ask",
        {
          method: "POST",
          token,
          body: JSON.stringify({
            query,
            top_k: 5,
          }),
        },
      );

      if (
        !response ||
        typeof response.answer !== "string" ||
        !Array.isArray(response.sources)
      ) {
        throw new Error("The assistant returned an invalid response.");
      }

      setMsgs((current) => [
        ...current,
        {
          role: "ai",
          text: response.answer,
          sources: response.sources,
        },
      ]);
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "Unable to get an answer. Please try again.";

      setError(message);
    } finally {
      setBusy(false);
    }
  };

  const lastAssistantMessage = useMemo(
    () =>
      [...msgs]
        .reverse()
        .find((message) => message.role === "ai"),
    [msgs],
  );

  const openReference = useCallback((source: AssistantSourceDto) => {
    setSelectedSource(source);
    setRefViewerOpen(true);
    setSidebarOpen(true);
  }, []);

  // Render inline [Source N] citations as clickable blue links.
  const renderCitedText = useCallback(
    (text: string, sources: AssistantSourceDto[] | undefined): string => {
      const sourceMap = new Map(
        sources?.map((s) => [s.source_number, s]) ?? [],
      );
      return text.replace(SOURCE_CITATION_RE, (citation, number) =>
        sourceMap.has(Number(number))
          ? `[${citation}](#reference-source-${number})`
          : citation,
      );
    },
    [],
  );

  // Return source numbers actually cited in the answer text, in order of
  // appearance. Used to filter the sidebar to cited sources only.
  const getCitedSourceNumbers = useCallback(
    (text: string): number[] => {
      const numbers: number[] = [];
      let match: RegExpExecArray | null;
      SOURCE_CITATION_RE.lastIndex = 0;
      while ((match = SOURCE_CITATION_RE.exec(text)) !== null) {
        const n = Number(match[1]);
        if (!numbers.includes(n)) numbers.push(n);
      }
      return numbers;
    },
    [],
  );

  // Return only the sources that are actually cited in the given message's
  // answer text, preserving their original source_number order.
  const citedSources = useCallback(
    (message: Msg): AssistantSourceDto[] => {
      if (!message.sources) return [];
      const citedNumbers = new Set(getCitedSourceNumbers(message.text));
      return message.sources.filter((s) => citedNumbers.has(s.source_number));
    },
    [getCitedSourceNumbers],
  );

  const composer = (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void ask(q);
      }}
      className="flex items-center gap-2 rounded-2xl bg-white p-2 pl-4 shadow-sm ring-1 ring-black/10 focus-within:ring-2 focus-within:ring-blue-600"
    >
      <input
        value={q}
        onChange={(event) => setQ(event.target.value)}
        placeholder="Ask about your documents…"
        disabled={busy}
        className="flex-1 bg-transparent text-sm outline-none disabled:opacity-60"
      />

      <button
        type="submit"
        disabled={busy || !q.trim()}
        aria-label="Send"
        className="grid h-9 w-9 place-items-center rounded-2xl bg-[#0071e3] text-white disabled:opacity-40"
      >
        <Icon name="move" />
      </button>
    </form>
  );

  if (!msgs.length) {
    return (
      <div className="mx-auto flex h-full max-w-2xl flex-col justify-center pb-16">
        <h1 className="mb-1 text-center text-2xl font-semibold tracking-tight">
          What do you want to know?
        </h1>

        <p className="mb-6 text-center text-sm text-slate-500">
          Answers come only from documents you can access, with sources.
        </p>

        {composer}

        {error && (
          <p className="mt-3 text-sm text-red-600">{error}</p>
        )}

        <div className="mt-4 grid gap-2 sm:grid-cols-3">
          {STARTERS.map(([title, prompt]) => (
            <button
              key={title}
              onClick={() => void ask(prompt)}
              disabled={busy}
              className="rounded-2xl bg-white p-3 text-left text-sm shadow-sm ring-1 ring-black/10 transition hover:ring-blue-300 disabled:opacity-50"
            >
              <div className="font-medium">{title}</div>
              <div className="mt-0.5 text-slate-500">{prompt}</div>
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto flex h-full max-w-5xl gap-8">
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 space-y-6 overflow-auto pb-4">
          {lastAssistantMessage && citedSources(lastAssistantMessage).length > 0 && (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setSidebarOpen(true)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-white border border-slate-200 text-xs font-medium text-slate-700 hover:bg-slate-50 transition-colors"
                aria-label={`Open sources sidebar (${citedSources(lastAssistantMessage).length} sources)`}
              >
                <Icon name="doc" className="h-3 w-3 text-slate-500" />
                <span>Sources ({citedSources(lastAssistantMessage).length})</span>
              </button>
            </div>
          )}
          {msgs.map((message, index) => (
            message.role === "user" ? (
              <div key={index} className="flex justify-end">
                <div className="max-w-[80%] rounded-2xl rounded-br-md bg-[#0071e3] px-4 py-2 text-sm text-white">
                  {message.text}
                </div>
              </div>
            ) : (
              <div key={index} className="flex gap-3">
                <span className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-[#0071e3] text-xs text-white">
                  <Icon name="sparkle" className="h-3.5 w-3.5" />
                </span>

                <div className="min-w-0 text-sm leading-relaxed">
                  <div className="max-w-none">
                    <ReactMarkdown
                      // eslint-disable-next-line react/no-children-prop
                      children={String(
                        renderCitedText(message.text, message.sources),
                      )}
                      components={{
                        h1: ({ node, ...props }) => (
                          <h2
                            {...props}
                            className="text-base font-semibold text-slate-900 mt-4 mb-2"
                          />
                        ),
                        h2: ({ node, ...props }) => (
                          <h3
                            {...props}
                            className="text-sm font-semibold text-slate-900 mt-3 mb-1.5"
                          />
                        ),
                        h3: ({ node, ...props }) => (
                          <h4
                            {...props}
                            className="text-sm font-semibold text-slate-800 mt-2 mb-1"
                          />
                        ),
                        p: ({ node, ...props }) => (
                          <p {...props} className="mb-2.5 leading-relaxed" />
                        ),
                        ul: ({ node, ...props }) => (
                          <ul
                            {...props}
                            className="list-disc list-inside mb-2.5 space-y-1 pl-4"
                          />
                        ),
                        ol: ({ node, ...props }) => (
                          <ol
                            {...props}
                            className="list-decimal list-inside mb-2.5 space-y-1 pl-4"
                          />
                        ),
                        li: ({ node, ...props }) => (
                          <li {...props} className="mb-1 leading-relaxed" />
                        ),
                        strong: ({ node, ...props }) => (
                          <strong {...props} className="font-semibold" />
                        ),
                        em: ({ node, ...props }) => (
                          <em {...props} className="italic" />
                        ),
                        code: ({ node, ...props }) => (
                          <code
                            {...props}
                            className="text-xs bg-slate-100 px-1 py-0.5 rounded"
                          />
                        ),
                        a: ({ node, href, children, ...props }) => (
                          <a
                            {...props}
                            href={href}
                            onClick={(event) => {
                              const match = href?.match(
                                /^#reference-source-(\d+)$/,
                              );
                              const source = match
                                ? message.sources?.find(
                                    (item) =>
                                      item.source_number === Number(match[1]),
                                  )
                                : undefined;
                              if (source) {
                                event.preventDefault();
                                openReference(source);
                              }
                            }}
                            className="text-blue-600 underline underline-offset-4"
                          >
                            {children}
                          </a>
                        ),
                        blockquote: ({ node, ...props }) => (
                          <blockquote
                            {...props}
                            className="border-l-2 border-slate-300 pl-4 italic text-slate-600 my-2"
                          />
                        ),
                      }}
                    />
                  </div>
                </div>
              </div>
            )
          ))}

          {busy && (
            <p className="pl-10 text-sm text-slate-400">
              Searching documents…
            </p>
          )}

          {error && (
            <p className="pl-10 text-sm text-red-600">{error}</p>
          )}
        </div>

        {composer}
      </div>

      {sidebarOpen && lastAssistantMessage?.sources?.length && (
        <aside
          className="w-72 shrink-0 lg:block transition-all duration-200 ease-in-out"
        >
          <div className="flex items-center justify-between px-4 py-3 border-b border-slate-100 bg-slate-50 shrink-0">
            <h2 className="text-sm font-medium text-slate-900">
              Sources
            </h2>
            <button
              type="button"
              onClick={() => setSidebarOpen(false)}
              className="grid h-7 w-7 shrink-0 place-items-center rounded-full text-slate-500 hover:bg-slate-100"
              aria-label="Close sources sidebar"
            >
              <Icon name="x" className="h-4 w-4" />
            </button>
          </div>
          <div className="space-y-2 p-3 overflow-y-auto">
            {citedSources(lastAssistantMessage).map((source) => (
              <button
                key={`${source.document_id}-${source.source_number}`}
                type="button"
                onClick={() => openReference(source)}
                className="w-full flex items-start gap-1 rounded-lg bg-slate-50 p-2 text-left hover:bg-blue-50 transition-colors border border-transparent hover:border-blue-200"
                aria-label={`Open ${source.document_name} page ${source.page_number ?? "unknown"}`}
              >
                <span className="text-xs font-medium text-blue-600">
                  [Source {source.source_number}]
                </span>
                <span className="text-xs text-slate-500 truncate">
                  {source.document_name}
                </span>
                {source.page_number != null && (
                  <span className="text-xs text-slate-400">
                    — Page {source.page_number}
                  </span>
                )}
              </button>
            ))}
          </div>
        </aside>
      )}

      <ReferenceViewer
        open={refViewerOpen}
        onClose={() => setRefViewerOpen(false)}
        source={selectedSource}
        token={token}
      />
    </div>
  );
}
