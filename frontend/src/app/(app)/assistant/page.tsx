"use client";
import { useState } from "react";
import { glyph, Icon } from "@/components/ui";
import { useKMS } from "@/lib/store";
import { Item } from "@/lib/types";

interface Msg { role: "user" | "ai"; text: string; sources?: Item[] }
const STARTERS = [["Leave policy", "What is our leave policy?"], ["Security", "Summarize the security handbook"], ["Budget", "Where is the Q4 budget?"]];

export default function Assistant() {
  const { items, inspect } = useKMS();
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);

  const ask = (text: string) => {
    if (!text.trim() || busy) return;
    setMsgs((m) => [...m, { role: "user", text }]);
    setQ(""); setBusy(true);
    const words = text.toLowerCase().split(/\W+/).filter((w) => w.length > 3);
    const files = items.filter((i) => i.kind === "file" && !i.deleted);
    const hit = files.filter((f) => words.some((w) => f.name.toLowerCase().includes(w)));
    const sources = (hit.length ? hit : files.slice(0, 2)).slice(0, 3);
    setTimeout(() => {
      setMsgs((m) => [...m, { role: "ai", text: `Based on ${sources.length} document${sources.length > 1 ? "s" : ""} in your workspace, here is what I found. This is placeholder text; connect the assistant API to return grounded answers.`, sources }]);
      setBusy(false);
    }, 700);
  };

  const composer = (
    <form onSubmit={(e) => { e.preventDefault(); ask(q); }}
      className="flex items-center gap-2 rounded-2xl bg-white p-2 pl-4 shadow-sm ring-1 ring-black/10 focus-within:ring-2 focus-within:ring-blue-600">
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about your documents…" className="flex-1 bg-transparent text-sm outline-none" />
      <button disabled={busy || !q.trim()} aria-label="Send" className="grid h-9 w-9 place-items-center rounded-2xl bg-[#0071e3] text-white disabled:opacity-40"><Icon name="move" /></button>
    </form>
  );

  if (!msgs.length)
    return (
      <div className="mx-auto flex h-full max-w-2xl flex-col justify-center pb-16">
        <h1 className="mb-1 text-center text-2xl font-semibold tracking-tight">What do you want to know?</h1>
        <p className="mb-6 text-center text-sm text-slate-500">Answers come only from documents you can access, with sources.</p>
        {composer}
        <div className="mt-4 grid gap-2 sm:grid-cols-3">
          {STARTERS.map(([t, p]) => (
            <button key={t} onClick={() => ask(p)} className="rounded-2xl bg-white p-3 text-left text-sm shadow-sm ring-1 ring-black/10 transition hover:ring-blue-300">
              <div className="font-medium">{t}</div><div className="mt-0.5 text-slate-500">{p}</div>
            </button>
          ))}
        </div>
      </div>
    );

  const last = [...msgs].reverse().find((m) => m.sources);
  return (
    <div className="mx-auto flex h-full max-w-5xl gap-8">
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 space-y-6 overflow-auto pb-4">
          {msgs.map((m, n) =>
            m.role === "user" ? (
              <div key={n} className="flex justify-end"><div className="max-w-[80%] rounded-2xl rounded-br-md bg-[#0071e3] px-4 py-2 text-sm text-white">{m.text}</div></div>
            ) : (
              <div key={n} className="flex gap-3">
                <span className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-[#0071e3] text-xs text-white"><Icon name="sparkle" className="h-3.5 w-3.5" /></span>
                <div className="text-sm leading-relaxed">
                  {m.text}
                  <div className="mt-2 flex flex-wrap gap-1.5 lg:hidden">
                    {m.sources?.map((s) => <button key={s.id} onClick={() => inspect(s)} className="flex items-center rounded-lg bg-white px-2 py-1 text-xs ring-1 ring-black/10">{glyph(s.ext)}{s.name}</button>)}
                  </div>
                </div>
              </div>
            ),
          )}
          {busy && <p className="pl-10 text-sm text-slate-400">Searching documents…</p>}
        </div>
        {composer}
      </div>
      <aside className="hidden w-72 shrink-0 lg:block">
        <h2 className="mb-3 text-sm font-medium text-slate-500">Sources</h2>
        <div className="space-y-2">
          {last?.sources?.map((s) => (
            <button key={s.id} onClick={() => inspect(s)} className="block w-full rounded-2xl bg-white p-3 text-left shadow-sm ring-1 ring-black/10 transition hover:ring-blue-300">
              <div className="flex items-center text-sm font-medium">{glyph(s.ext)}<span className="truncate">{s.name}</span></div>
              <p className="mt-2 text-xs leading-relaxed text-slate-500">Excerpt from the matching section appears here.</p>
            </button>
          ))}
        </div>
      </aside>
    </div>
  );
}
