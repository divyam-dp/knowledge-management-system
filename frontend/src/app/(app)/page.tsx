"use client";
import { useEffect, useRef, useState } from "react";
import { Btn, glyph, Icon, StatusBadge } from "@/components/ui";
import { apiRequest } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useKMS } from "@/lib/store";
import { Item, Membership } from "@/lib/types";

const COLS = "grid-cols-[32px_1fr_100px_110px] sm:grid-cols-[32px_1fr_120px_90px_110px_110px]";

export default function Home() {
  const { items, inspect, trash, createFolder, uploadFiles, rename: renameItem, move: moveItems, loading } = useKMS();
  const { user, token } = useAuth();
  const [memberCount, setMemberCount] = useState<number | null>(null);
  const [tab, setTab] = useState<"mine" | "shared">("mine");
  const [folder, setFolder] = useState<string | null>(null);
  const [view, setView] = useState<"list" | "grid">("list");
  const [sel, setSel] = useState<string[]>([]);
  const [clip, setClip] = useState<{ ids: string[]; mode: "cut" | "copy" } | null>(null);
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const [tree, setTree] = useState(true);
  const [open, setOpen] = useState<string[]>(["f1"]);
  const file = useRef<HTMLInputElement>(null);
  const role = user?.role ?? "MEMBER";

  useEffect(() => {
    if (!token || !user?.organization_id) {
      return;
    }
    let cancelled = false;
    apiRequest<Membership[]>(`/organizations/${user.organization_id}/members/`, { token })
      .then((data) => {
        if (!cancelled) setMemberCount(Array.isArray(data) ? data.length : null);
      })
      .catch(() => {
        if (!cancelled) setMemberCount(null);
      });
    return () => {
      cancelled = true;
    };
  }, [token, user?.organization_id]);

  const live = items.filter((i) => !i.deleted);
  const rows = live.filter((i) => i.scope === tab && i.parent === folder);
  const folders = live.filter((i) => i.kind === "folder");
  const can = role !== "VIEWER";
  const one = sel.length === 1 ? live.find((i) => i.id === sel[0]) : undefined;

  const path: Item[] = [];
  for (let c: string | null = folder; c; ) {
    const f = live.find((i) => i.id === c);
    if (!f) break;
    path.unshift(f);
    c = f.parent;
  }

  const go = (id: string | null) => { setFolder(id); setSel([]); };
  const move = (target: string | null, ids: string[]) => {
    const ok = ids.filter((x) => x !== target);
    if (ok.length) moveItems(ok, target);
  };
  const rename = () => {
    if (!one) return;
    const n = window.prompt("Rename to", one.name);
    if (n) renameItem(one, n);
  };
  const newFolder = () => {
    const n = window.prompt("Folder name");
    if (n) createFolder(n, folder);
  };
  const upload = (fl: FileList | null) => {
    if (fl && fl.length) uploadFiles(fl, folder);
  };
  const paste = () => {
    if (!clip || clip.mode !== "cut") return;
    move(folder, clip.ids);
    setClip(null);
  };

  const renderTree = (parent: string | null, depth: number): React.ReactNode =>
    folders.filter((f) => f.parent === parent && f.scope === "mine").map((f) => {
      const kids = folders.some((k) => k.parent === f.id);
      const isOpen = open.includes(f.id);
      return (
        <div key={f.id}>
          <div style={{ paddingLeft: depth * 14 + 4 }}
            className={`flex items-center gap-0.5 rounded-lg py-1 pr-2 text-sm ${folder === f.id ? "bg-blue-50 font-medium text-blue-700" : "text-slate-600 hover:bg-slate-100"}`}
            onDragOver={(e) => e.preventDefault()} onDrop={() => can && move(f.id, sel)}>
            <button className="grid h-5 w-5 place-items-center text-slate-400" aria-label="Expand" onClick={() => setOpen(isOpen ? open.filter((x) => x !== f.id) : [...open, f.id])}>
              {kids && <Icon name={isOpen ? "down" : "right"} className="h-3.5 w-3.5" />}
            </button>
            <button className="flex flex-1 items-center truncate text-left" onClick={() => { setTab("mine"); go(f.id); }}>{glyph("folder")}{f.name}</button>
          </div>
          {isOpen && renderTree(f.id, depth + 1)}
        </div>
      );
    });

  const ab = "inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-sm hover:bg-white/15 disabled:pointer-events-none disabled:opacity-40";
  const stat = (n: number | string, l: string) => <div className="flex justify-between"><span>{l}</span><b className="font-medium text-slate-900">{n}</b></div>;

  return (
    <div className="mx-auto max-w-[1600px]" onClick={() => setMenu(null)} onContextMenu={() => setMenu(null)}>
      <div className="mb-6">
        <h1 className="text-[28px] font-semibold tracking-tight text-slate-900">Home</h1>
        <p className="mt-1 text-sm text-slate-500">Manage and browse your workspace resources.</p>
      </div>

      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-400">Workspace</p>
          <div className="inline-flex rounded-full bg-black/[0.05] p-1">
            {(["mine", "shared"] as const).map((t) => (
              <button key={t} onClick={() => { setTab(t); go(null); setMenu(null); }}
                className={`rounded-full px-4 py-2 text-sm font-medium transition ${tab === t ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800"}`}>
                {t === "mine" ? "My Resources" : "Shared"}
              </button>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-full bg-black/[0.05] p-1">
            {(["list", "grid"] as const).map((v) => (
              <button key={v} aria-label={`${v} view`} title={`${v === "list" ? "List" : "Grid"} view`} onClick={() => setView(v)}
                className={`grid h-9 w-10 place-items-center rounded-full transition ${view === v ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800"}`}><Icon name={v} className="h-4 w-4" /></button>
            ))}
          </div>
          <button onClick={() => setTree(!tree)} aria-label="Toggle details panel" title="Details panel" className={`inline-flex h-9 items-center gap-2 rounded-full px-3 text-sm font-medium transition ${tree ? "bg-slate-900 text-white" : "bg-black/[0.05] text-slate-600 hover:bg-black/[0.08]"}`}>
            <Icon name="info" className="h-4 w-4" /><span className="hidden sm:inline">Details</span>
          </button>
        </div>
      </div>

      <div className="mb-6 flex min-h-10 flex-wrap items-center gap-2.5">
        {sel.length ? (
          <div className="flex flex-wrap items-center gap-1 rounded-2xl bg-slate-900 p-1.5 pl-4 text-sm text-white shadow-sm">
            <span className="mr-2 font-medium">{sel.length} selected</span>
            <button className={ab} disabled={!can} onClick={() => setClip({ ids: sel, mode: "cut" })}><Icon name="scissors" />Cut</button>
            <button className={ab} disabled title="Copy is not supported by the backend yet" onClick={() => setClip({ ids: sel, mode: "copy" })}><Icon name="copy" />Copy</button>
            <select aria-label="Move to" disabled={!can} value="" onChange={(e) => move(e.target.value === "root" ? null : e.target.value, sel)} className={`${ab} bg-transparent [&>option]:text-slate-900`}>
              <option value="" disabled>Move to...</option>
              <option value="root">Root</option>
              {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
            <button className={ab} disabled={!can || !one} onClick={rename}><Icon name="edit" />Rename</button>
            <button className={ab} disabled={!one} onClick={() => one && inspect(one)}><Icon name="info" />Details</button>
            <button className={`${ab} text-red-300 hover:bg-white/10`} disabled={!can} onClick={() => { trash(sel); setSel([]); }}><Icon name="trash" />Delete</button>
            <button className={ab} aria-label="Clear selection" onClick={() => setSel([])}><Icon name="x" /></button>
          </div>
        ) : (
          <>
            <Btn primary icon="plus" disabled={!can} onClick={newFolder}>New folder</Btn>
            <Btn icon="upload" disabled={!can} onClick={() => file.current?.click()}>Upload</Btn>
          </>
        )}
        {clip && <Btn icon="clipboard" disabled={!can} onClick={paste}>Paste {clip.ids.length}</Btn>}
        <input ref={file} type="file" multiple hidden onChange={(e) => { upload(e.target.files); e.target.value = ""; }} />
      </div>

      <div className="flex items-start gap-6">
        {tree && (
          <div className="hidden w-64 shrink-0 rounded-2xl bg-white p-3 shadow-sm ring-1 ring-black/5 lg:block">
            <div className={`rounded-xl px-3 py-2 text-sm ${folder === null && tab === "mine" ? "bg-blue-50 font-medium text-blue-700" : "text-slate-600 hover:bg-slate-100"}`}
              onDragOver={(e) => e.preventDefault()} onDrop={() => can && move(null, sel)}>
              <button className="w-full text-left" onClick={() => { setTab("mine"); go(null); }}>All files</button>
            </div>
            <div className="mt-1 space-y-0.5">{renderTree(null, 0)}</div>
            <div className="mx-2 mt-4 space-y-2 border-t border-slate-100 pt-4 text-xs text-slate-500">
              {stat(live.filter((i) => i.kind === "file").length, "Documents")}
              {stat(folders.length, "Folders")}
              {stat(memberCount ?? "—", "Members")}
              {stat(items.filter((i) => i.deleted).length, "In recycle bin")}
            </div>
          </div>
        )}

        <div className="min-w-0 flex-1 overflow-hidden rounded-2xl bg-white shadow-sm ring-1 ring-black/5">
          <div className="flex items-center gap-2 border-b border-slate-100 px-5 py-4 text-sm">
            <button className="text-slate-500 hover:text-slate-900" onClick={() => go(null)}>{tab === "mine" ? "My Resources" : "Shared Resources"}</button>
            {path.map((p) => (
              <span key={p.id} className="flex items-center gap-1.5" onDragOver={(e) => e.preventDefault()} onDrop={() => can && move(p.id, sel)}>
                <Icon name="right" className="h-3.5 w-3.5 text-slate-300" />
                <button className="font-medium hover:underline" onClick={() => go(p.id)}>{p.name}</button>
              </span>
            ))}
          </div>

          {loading ? (
            <div className="space-y-3 p-6">{[0, 1, 2].map((n) => <div key={n} className="h-11 animate-pulse rounded-xl bg-slate-100" />)}</div>
          ) : !rows.length ? (
            <div className="px-6 py-24 text-center text-sm text-slate-500">
              <div className="mx-auto mb-4 grid h-14 w-14 place-items-center rounded-2xl bg-slate-100 text-slate-400"><Icon name="folder" className="h-7 w-7" /></div>
              <p className="text-base font-medium text-slate-700">This folder is empty</p>
              <p className="mt-1">Upload a file or create a folder to get started.</p>
              {can && <div className="mt-5"><Btn icon="upload" onClick={() => file.current?.click()}>Upload a file</Btn></div>}
            </div>
          ) : (
            <div className={view === "grid" ? "grid grid-cols-2 gap-4 p-5 sm:grid-cols-3 xl:grid-cols-5" : "p-3"}>
              {view === "list" && (
                <div className={`grid ${COLS} px-1 pb-1 text-xs font-medium text-slate-500`}>
                  <span /><span className="px-2 py-1.5">Name</span><span className="hidden px-2 py-1.5 sm:block">Modified</span><span className="px-2 py-1.5">Size</span><span className="hidden px-2 py-1.5 sm:block">Owner</span><span className="px-2 py-1.5">Status</span>
                </div>
              )}
              {rows.map((i) => {
                const on = sel.includes(i.id);
                const cut = clip?.mode === "cut" && clip.ids.includes(i.id);
                const common = {
                  draggable: can,
                  onDragStart: () => { if (!on) setSel([i.id]); },
                  onDragOver: (e: React.DragEvent) => i.kind === "folder" && e.preventDefault(),
                  onDrop: () => i.kind === "folder" && can && move(i.id, sel),
                  onClick: (e: React.MouseEvent) => { e.stopPropagation(); setMenu(null); setSel(e.ctrlKey || e.metaKey ? (on ? sel.filter((x) => x !== i.id) : [...sel, i.id]) : [i.id]); },
                  onDoubleClick: () => (i.kind === "folder" ? go(i.id) : inspect(i)),
                  onContextMenu: (e: React.MouseEvent) => { e.preventDefault(); if (!on) setSel([i.id]); setMenu({ x: e.clientX, y: e.clientY }); },
                };
                const box = <input type="checkbox" className="h-4 w-4 accent-blue-600" aria-label={`Select ${i.name}`} checked={on} onClick={(e) => e.stopPropagation()}
                  onChange={() => setSel(on ? sel.filter((x) => x !== i.id) : [...sel, i.id])} />;
                const cls = `cursor-default select-none transition-colors ${cut ? "opacity-50" : ""}`;
                const ic = glyph(i.kind === "folder" ? "folder" : i.ext, view === "grid");
                return view === "list" ? (
                  <div key={i.id} {...common} className={`grid ${COLS} items-center rounded-xl px-2 py-3 text-sm ${on ? "bg-blue-50/70" : "hover:bg-slate-50"} ${cls}`}>
                    <span className="pl-2">{box}</span>
                    <span className="flex items-center truncate px-2">{ic}<span className="truncate">{i.name}</span></span>
                    <span className="hidden px-2 text-slate-500 sm:block">{i.modified}</span>
                    <span className="px-2 text-slate-500">{i.size ?? "—"}</span>
                    <span className="hidden truncate px-2 text-slate-500 sm:block">{i.owner}</span>
                    <span className="px-2"><StatusBadge s={i.status} /></span>
                  </div>
                ) : (
                  <div key={i.id} {...common} className={`relative rounded-2xl p-5 text-sm ring-1 ${on ? "bg-blue-50/70 ring-blue-300" : "ring-black/10 hover:bg-slate-50"} ${cls}`}>
                    <span className="absolute left-3 top-3">{box}</span>
                    <div className="flex justify-center py-3">{ic}</div>
                    <div className="truncate text-center">{i.name}</div>
                    <div className="mt-0.5 text-center text-xs text-slate-500">{i.size ?? "Folder"}</div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {menu && (
        <ul className="fixed z-40 w-48 rounded-2xl bg-white p-1.5 text-sm shadow-lg ring-1 ring-black/10" style={{ left: menu.x, top: menu.y }}>
          {[
            ["Open", () => (one?.kind === "folder" ? go(one.id) : one && inspect(one)), true],
            ["Rename", rename, can],
            ["Cut", () => setClip({ ids: sel, mode: "cut" }), can],
            ["Copy", () => setClip({ ids: sel, mode: "copy" }), false],
            ["Details", () => one && inspect(one), true],
            ["Delete", () => { trash(sel); setSel([]); }, can],
          ].map(([l, fn, ok]) => (
            <li key={l as string}>
              <button disabled={!ok} onClick={fn as () => void} className={`w-full rounded-lg px-3 py-1.5 text-left hover:bg-slate-50 disabled:opacity-40 ${l === "Delete" ? "text-red-600" : ""}`}>{l as string}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
