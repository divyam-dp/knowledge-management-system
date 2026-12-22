"use client";
import { useState } from "react";
import { Btn, glyph, PageHeader, td, th } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useKMS } from "@/lib/store";

export default function RecycleBin() {
  const { items, restore, purge } = useKMS();
  const { user } = useAuth();
  const role = user?.role ?? "MEMBER";
  const [sel, setSel] = useState<string[]>([]);
  const [pending, setPending] = useState(false);
  const bin = items.filter((i) => i.deleted);
  const can = role === "OWNER" || role === "ADMIN" || role === "MEMBER";
  const where = (p: string | null) => items.find((i) => i.id === p)?.name ?? "Root";
  const del = async (ids: string[], msg: string) => {
    if (pending || ids.length === 0 || !window.confirm(msg)) return;
    setPending(true);
    try {
      await purge(ids);
      setSel([]);
    } finally {
      setPending(false);
    }
  };

  return (
    <div>
      <PageHeader title="Recycle Bin">
        <Btn disabled={!can || !sel.length || pending} onClick={() => { restore(sel); setSel([]); }}>Restore</Btn>
        <Btn danger disabled={!can || !sel.length || pending} onClick={() => { void del(sel, `Permanently delete ${sel.length} item(s)? This cannot be undone.`); }}>{pending ? "Deleting..." : "Delete Permanently"}</Btn>
        <Btn danger disabled={!can || !bin.length || pending} onClick={() => { void del(bin.map((i) => i.id), "Empty the Recycle Bin? This cannot be undone."); }}>{pending ? "Deleting..." : "Empty Recycle Bin"}</Btn>
      </PageHeader>
      {!bin.length ? (
        <p className="rounded-2xl border border-black/5 shadow-sm bg-white p-12 text-center text-sm text-slate-500">The Recycle Bin is empty. Deleted items appear here.</p>
      ) : (
        <table className="w-full rounded-2xl border border-black/5 shadow-sm bg-white">
          <thead className="border-b border-slate-200 bg-slate-50"><tr><th className="w-8" /><th className={th}>Name</th><th className={th}>Original location</th><th className={th}>Deleted by</th><th className={th}>Deleted</th></tr></thead>
          <tbody>
            {bin.map((i) => (
              <tr key={i.id} className="border-b border-slate-100">
                <td className="pl-3"><input type="checkbox" aria-label={`Select ${i.name}`} checked={sel.includes(i.id)} onChange={() => setSel(sel.includes(i.id) ? sel.filter((x) => x !== i.id) : [...sel, i.id])} /></td>
                <td className={td}>{glyph(i.kind === "folder" ? "folder" : i.ext)} {i.name}</td>
                <td className={`${td} text-slate-500`}>{where(i.parent)}</td>
                <td className={`${td} text-slate-500`}>{i.deleted?.by}</td>
                <td className={`${td} text-slate-500`}>{i.deleted?.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
