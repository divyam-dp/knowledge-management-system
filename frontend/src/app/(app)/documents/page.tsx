"use client";
import { useState } from "react";
import { glyph, Icon, input, StatusBadge, td, th } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useKMS } from "@/lib/store";

type Key = "name" | "size" | "owner" | "modified";
const TYPES = ["All", "pdf", "docx", "xlsx", "pptx"];

export default function Documents() {
  const { items, inspect, trash, rename: renameItem, move: moveItems, download } = useKMS();
  const { user } = useAuth();
  const role = user?.role ?? "MEMBER";
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [type, setType] = useState("All");
  const [sort, setSort] = useState<Key>("name");
  const can = role !== "VIEWER";

  const all = items.filter((i) => i.kind === "file" && !i.deleted);
  const docs = all
    .filter((i) => i.name.toLowerCase().includes(q.toLowerCase()) && (!status || i.status === status) && (type === "All" || i.ext === type))
    .sort((a, b) => String(a[sort]).localeCompare(String(b[sort]), undefined, { numeric: true }));
  const where = (p: string | null) => items.find((i) => i.id === p)?.name ?? "Root";
  const close = (e: React.MouseEvent) => e.currentTarget.closest("details")?.removeAttribute("open");
  const rename = (e: React.MouseEvent, id: string, cur: string) => { close(e); const n = window.prompt("Rename to", cur); const item = items.find((i) => i.id === id); if (n && item) renameItem(item, n); };
  const moveTo = (e: React.MouseEvent, id: string) => {
    close(e);
    const n = window.prompt("Move to folder (name, or Root)");
    const f = items.find((i) => i.kind === "folder" && i.name.toLowerCase() === n?.toLowerCase());
    if (f) moveItems([id], f.id); else if (n?.toLowerCase() === "root") moveItems([id], null);
  };
  const head = (k: Key, l: string) => <th className={th}><button onClick={() => setSort(k)} className={sort === k ? "text-blue-700" : ""}>{l}{sort === k ? " ↑" : ""}</button></th>;
  const icon = "grid h-8 w-8 place-items-center rounded-lg text-slate-500 hover:bg-slate-100";
  const mi = "block w-full rounded-lg px-3 py-1.5 text-left text-sm hover:bg-slate-50";

  return (
    <div className="mx-auto max-w-6xl">
      <div className="mb-5">
        <h1 className="text-[28px] font-semibold tracking-tight">Documents</h1>
        <p className="text-sm text-slate-500">{all.length} documents you can access</p>
      </div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2 rounded-lg bg-white px-3 ring-1 ring-inset ring-black/10 focus-within:ring-2 focus-within:ring-blue-600">
          <Icon name="search" className="h-4 w-4 text-slate-400" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by name" className="h-8 w-48 bg-transparent text-sm outline-none" />
        </div>
        <div className="inline-flex rounded-lg bg-black/[0.06] p-1">
          {TYPES.map((t) => (
            <button key={t} onClick={() => setType(t)} className={`rounded-md px-3 py-1 text-sm font-medium ${type === t ? "bg-white shadow-sm" : "text-slate-500"}`}>{t === "All" ? "All" : t.toUpperCase()}</button>
          ))}
        </div>
        <select value={status} onChange={(e) => setStatus(e.target.value)} className={input} aria-label="Status filter">
          <option value="">All statuses</option><option>Indexed</option><option>Processing</option><option>Ready</option>
        </select>
      </div>
      <div className="rounded-2xl bg-white shadow-sm ring-1 ring-black/5">
        <table className="w-full">
          <thead className="border-b border-slate-100">
            <tr>{head("name", "Name")}{head("size", "Size")}<th className={`${th} hidden md:table-cell`}>Location</th><th className={`${th} hidden lg:table-cell`}>Owner</th><th className={th}>Status</th><th className="w-28" /></tr>
          </thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id} className="border-b border-slate-50 last:border-0 hover:bg-slate-50/70">
                <td className={`${td} font-medium`}><span className="flex items-center">{glyph(d.ext)}{d.name}</span></td>
                <td className={`${td} text-slate-500`}>{d.size}</td>
                <td className={`${td} hidden text-slate-500 md:table-cell`}>{where(d.parent)}</td>
                <td className={`${td} hidden text-slate-500 lg:table-cell`}>{d.owner}</td>
                <td className={td}><StatusBadge s={d.status} /></td>
                <td className={td}>
                  <div className="flex justify-end gap-0.5">
                    <button className={icon} aria-label="Preview" title="Preview" onClick={() => inspect(d)}><Icon name="eye" /></button>
                    <button className={icon} aria-label="Download" title="Download" onClick={() => void download(d)}><Icon name="download" /></button>
                    {can && (
                      <details className="relative">
                        <summary className={`${icon} cursor-pointer list-none`} aria-label="More actions"><Icon name="dots" /></summary>
                        <div className="absolute right-0 z-10 mt-1 w-36 rounded-2xl bg-white p-1.5 shadow-lg ring-1 ring-black/10">
                          <button className={mi} onClick={(e) => rename(e, d.id, d.name)}>Rename</button>
                          <button className={mi} onClick={(e) => moveTo(e, d.id)}>Move to…</button>
                          <button className={`${mi} text-red-600`} onClick={() => trash([d.id])}>Delete</button>
                        </div>
                      </details>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {!docs.length && <tr><td colSpan={6} className="p-12 text-center text-sm text-slate-500">No documents match your filters.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
