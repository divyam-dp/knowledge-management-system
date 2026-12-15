"use client";
import { useAuth } from "@/lib/auth";
import { useKMS } from "@/lib/store";
import { Btn, glyph, Icon, StatusBadge } from "./ui";

export default function Inspector() {
  const { inspected: i, inspect, trash, download } = useKMS();
  const { user } = useAuth();
  const role = user?.role ?? "MEMBER";
  return (
    <>
      {i && <div className="fixed inset-0 z-20 bg-slate-900/10" onClick={() => inspect(null)} />}
      <aside aria-hidden={!i}
        className={`fixed right-0 top-0 z-30 flex h-full w-[380px] max-w-full flex-col bg-white shadow-2xl ring-1 ring-black/10 transition-transform duration-200 ${i ? "translate-x-0" : "translate-x-full"}`}>
        {i && (
          <>
            <header className="flex items-center justify-between px-5 py-4">
              <h2 className="truncate font-semibold">{i.name}</h2>
              <button onClick={() => inspect(null)} className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Close details"><Icon name="x" /></button>
            </header>
            <div className="flex-1 space-y-6 overflow-auto px-5 pb-5">
              <div className="grid h-48 place-items-center rounded-2xl bg-slate-50 text-center text-sm text-slate-500 ring-1 ring-inset ring-black/10">
                <div className="space-y-3">{glyph(i.kind === "folder" ? "folder" : i.ext, true)}<p>{i.kind === "file" ? `Preview unavailable for .${i.ext}` : "Folder"}</p></div>
              </div>
              <dl className="grid grid-cols-[96px_1fr] gap-y-3 text-sm">
                <dt className="text-slate-500">Type</dt><dd>{i.kind === "folder" ? "Folder" : i.ext?.toUpperCase()}</dd>
                {i.size && <><dt className="text-slate-500">Size</dt><dd>{i.size}</dd></>}
                <dt className="text-slate-500">Owner</dt><dd>{i.owner}</dd>
                <dt className="text-slate-500">Modified</dt><dd>{i.modified}</dd>
                {i.status && <><dt className="text-slate-500">Status</dt><dd><StatusBadge s={i.status} /></dd></>}
              </dl>
            </div>
            <footer className="flex gap-2 border-t border-slate-100 p-4">
              {i.kind === "file" && <Btn primary icon="download" onClick={() => void download(i)}>Download</Btn>}
              <Btn danger icon="trash" disabled={role === "VIEWER"} onClick={() => trash([i.id])}>Delete</Btn>
            </footer>
          </>
        )}
      </aside>
    </>
  );
}
