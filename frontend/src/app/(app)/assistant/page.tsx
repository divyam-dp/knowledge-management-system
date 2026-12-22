
"use client";

import { useState } from "react";
import { Icon } from "@/components/ui";
import { apiRequest } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type {
  AssistantAskResponse,
  AssistantSourceDto,
} from "@/lib/types";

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

export default function Assistant() {
  const { token } = useAuth();

  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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
        }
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
        err instanceof Error
          ? err.message
          : "Unable to get an answer. Please try again.";

      setError(message);
    } finally {
      setBusy(false);
    }
  };

  const lastAssistantMessage = [...msgs]
    .reverse()
    .find((message) => message.role === "ai");

  const renderSource = (source: AssistantSourceDto) => (
    <div
      key={`${source.document_id}-${source.source_number}`}
      className="rounded-xl bg-white p-3 text-left shadow-sm ring-1 ring-black/10"
    >
      <div className="flex items-center gap-2 text-sm font-medium">
        <Icon name="doc" className="h-4 w-4 shrink-0 text-slate-500" />
        <span className="truncate">{source.document_name}</span>
      </div>

      {source.section_title && (
        <p className="mt-2 text-xs text-slate-600">
          Section: {source.section_title}
        </p>
      )}

      {source.page_number != null && (
        <p className="mt-1 text-xs text-slate-500">
          Page: {source.page_number}
        </p>
      )}

      <p className="mt-1 text-xs text-slate-400">
        Source {source.source_number}
      </p>
    </div>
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
          {msgs.map((message, index) =>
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
                  <div className="whitespace-pre-wrap">
                    {message.text}
                  </div>

                  <div className="mt-3 grid gap-2 lg:hidden">
                    {message.sources?.map(renderSource)}
                  </div>
                </div>
              </div>
            )
          )}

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

      <aside className="hidden w-72 shrink-0 lg:block">
        <h2 className="mb-3 text-sm font-medium text-slate-500">
          Sources
        </h2>

        <div className="space-y-2">
          {lastAssistantMessage?.sources?.length ? (
            lastAssistantMessage.sources.map(renderSource)
          ) : (
            <p className="text-xs text-slate-400">
              No sources returned.
            </p>
          )}
        </div>
      </aside>
    </div>
  );
}
