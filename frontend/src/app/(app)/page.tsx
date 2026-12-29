"use client";
import { useEffect, useRef, useState } from "react";
import { Btn, Icon } from "@/components/ui";
import ProcessingQueue, { type ProcessingJob } from "@/components/ProcessingQueue";
import WorkspaceDetailsPanel from "@/components/workspace/WorkspaceDetailsPanel";
import WorkspaceListView from "@/components/workspace/WorkspaceListView";
import WorkspaceTableView from "@/components/workspace/WorkspaceTableView";
import WorkspaceTilesView from "@/components/workspace/WorkspaceTilesView";
import ShareDialog from "@/components/workspace/ShareDialog";
import WorkspaceToolbar, {
  type WorkspaceKindFilter,
  type WorkspaceSizeFilter,
  type WorkspaceSortDirection,
  type WorkspaceSortField,
  type WorkspaceViewMode,
} from "@/components/workspace/WorkspaceToolbar";
import { apiRequest, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useKMS } from "@/lib/store";
import {
  Item,
  Membership,
  OrganizationUserDto,
  UploadQueueEntry,
} from "@/lib/types";

function normalizeProcessingStage(
  stage: string | null | undefined,
  status: string,
): ProcessingJob["stage"] {
  const value = (stage || status).trim().toLowerCase();

  switch (value) {
    case "extracting":
    case "extract":
      return "Extracting";
    case "chunking":
    case "chunk":
      return "Chunking";
    case "embedding":
    case "embed":
      return "Embedding";
    case "indexing":
    case "index":
      return "Indexing";
    case "completed":
    case "complete":
    case "done":
      return "Completed";
    case "queued":
    case "pending":
    case "processing":
    case "uploading":
    case "uploaded":
    case "retrying":
    default:
      return "Queued";
  }
}

function toProcessingJobs(entries: UploadQueueEntry[]): ProcessingJob[] {
  return entries
    .filter(
      (entry) =>
        entry.source === "server" && entry.status.toLowerCase() !== "cancelled",
    )
    .map((entry) => ({
      id: entry.jobId ?? entry.documentId ?? entry.clientId,
      name: entry.filename,
      stage: normalizeProcessingStage(entry.stage, entry.status),
      progress:
        typeof entry.progress === "number" && Number.isFinite(entry.progress)
          ? entry.progress
          : null,
      failed: entry.status.toLowerCase() === "failed",
      error: entry.error,
    }));
}

export default function Home() {
  const {
    items,
    inspect,
    refreshShared,
    trash,
    createFolder,
    uploadFiles,
    rename: renameItem,
    move: moveItems,
    loading,
    uploadQueue,
    cancelUpload,
    retryUpload,
  } = useKMS();
  const { user, token } = useAuth();
  const [memberCount, setMemberCount] = useState<number | null>(null);
  const [ownerDirectory, setOwnerDirectory] = useState<{
    token: string;
    names: Record<string, string>;
  } | null>(null);
  const [ownerDirectoryError, setOwnerDirectoryError] = useState<{
    token: string;
    message: string;
  } | null>(null);
  const [tab, setTab] = useState<"mine" | "shared">("mine");
  const [folder, setFolder] = useState<string | null>(null);
  const [view, setView] = useState<WorkspaceViewMode>("list");
  const [sortBy, setSortBy] = useState<WorkspaceSortField>("name");
  const [sortDirection, setSortDirection] =
    useState<WorkspaceSortDirection>("asc");
  const [kindFilter, setKindFilter] = useState<WorkspaceKindFilter>("all");
  const [sizeFilter, setSizeFilter] = useState<WorkspaceSizeFilter>("all");
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [sel, setSel] = useState<string[]>([]);
  const [shareOpen, setShareOpen] = useState(false);
  const [shareDocumentId, setShareDocumentId] = useState<string | null>(null);
  const [shareDocumentName, setShareDocumentName] = useState("");
  const [clip, setClip] = useState<{ ids: string[]; mode: "cut" | "copy" } | null>(null);
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const role = user?.role ?? "MEMBER";
  const canEditItem = (item: Item) => {
    if (item.externalShare) {
      return item.grantedPermission === "admin" || item.grantedPermission === "member";
    }
    if (role === "OWNER" || role === "ADMIN") return true;
    if (item.grantedPermission) return item.grantedPermission !== "viewer";
    return role !== "VIEWER";
  };
  const canMoveItem = (item: Item) =>
    canEditItem(item) && !item.externalShare;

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

  useEffect(() => {
    if (!token) return;

    let cancelled = false;
    apiRequest<OrganizationUserDto[]>("/users/", { token })
      .then((directory) => {
        if (cancelled) return;
        setOwnerDirectory({
          token,
          names: Object.fromEntries(
            (Array.isArray(directory) ? directory : []).map((entry) => [
              entry.id,
              entry.full_name,
            ]),
          ),
        });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setOwnerDirectoryError({
          token,
          message:
            err instanceof ApiError ? err.message : "Unable to load owner names.",
        });
      });

    return () => {
      cancelled = true;
    };
  }, [token]);

  const ownerNames =
    token && ownerDirectory?.token === token ? ownerDirectory.names : {};
  const ownerNamesError =
    token && ownerDirectoryError?.token === token
      ? ownerDirectoryError.message
      : null;
  const ownerNamesLoading = Boolean(
    token && ownerDirectory?.token !== token && !ownerNamesError,
  );

  const live = items.filter((i) => !i.deleted);
  // Tabs scope the root view; once inside a folder, show all of its contents
  // regardless of owner so nested folders/documents are never hidden.
  const scopedRows = live.filter((i) =>
    folder === null
      ? i.scope === tab && i.parent === null
      : i.parent === folder,
  );
  const rows = scopedRows
    .filter((item) => kindFilter === "all" || item.kind === kindFilter)
    .filter((item) => {
      if (sizeFilter === "all") return true;
      if (item.kind !== "file" || typeof item.sizeBytes !== "number") return false;
      return sizeFilter === "small"
        ? item.sizeBytes < 1024 * 1024
        : item.sizeBytes >= 1024 * 1024;
    })
    .sort((a, b) => {
      if (a.kind !== b.kind) {
        return a.kind === "folder" ? -1 : 1;
      }

      let comparison = 0;
      if (sortBy === "modified") {
        comparison =
          new Date(a.modifiedAt ?? 0).getTime() -
          new Date(b.modifiedAt ?? 0).getTime();
      } else if (sortBy === "size") {
        comparison = (a.sizeBytes ?? -1) - (b.sizeBytes ?? -1);
      } else if (sortBy === "type") {
        comparison = `${a.kind}:${a.ext ?? ""}`.localeCompare(
          `${b.kind}:${b.ext ?? ""}`,
        );
      } else {
        comparison = a.name.localeCompare(b.name);
      }
      return sortDirection === "asc" ? comparison : -comparison;
    });
  const folders = live.filter((i) => i.kind === "folder");
  const can = role !== "VIEWER";
  const selectedItems = sel
    .map((id) => live.find((item) => item.id === id))
    .filter((item): item is Item => item !== undefined);
  const canShare =
    selectedItems.length === 1 &&
    selectedItems[0].kind === "file" &&
    !selectedItems[0].deleted &&
    role !== "VIEWER";
  const canEditSelection =
    selectedItems.length > 0 && selectedItems.every(canEditItem);
  const canMoveSelection =
    selectedItems.length > 0 && selectedItems.every(canMoveItem);
  const canDeleteSelection =
    (role === "OWNER" || role === "ADMIN") &&
    selectedItems.every((item) => !item.externalShare);
  const canPaste =
    clip !== null &&
    clip.mode === "cut" &&
    clip.ids.every((id) => {
      const item = live.find((candidate) => candidate.id === id);
      return item !== undefined && canMoveItem(item);
    });

  useEffect(() => {
    if (tab !== "shared") return;
    queueMicrotask(() => {
      void refreshShared();
    });
    const interval = window.setInterval(() => {
      void refreshShared();
    }, 10000);
    return () => window.clearInterval(interval);
  }, [refreshShared, tab]);
  const one = selectedItems.length === 1 ? selectedItems[0] : undefined;
  const ownerNameFor = (ownerId: string) =>
    ownerNames[ownerId] ??
    (ownerId === user?.id
      ? user?.full_name ?? "You"
      : ownerNamesLoading
        ? "Loading..."
        : ownerNamesError
          ? "Unavailable"
          : "Unknown owner");
  const processingJobs = toProcessingJobs(uploadQueue);

  const runQueueAction = (
    jobId: string,
    action: (entry: UploadQueueEntry) => Promise<void>,
  ) => {
    const entry = uploadQueue.find(
      (candidate) =>
        (candidate.jobId ?? candidate.documentId ?? candidate.clientId) ===
        jobId,
    );
    if (entry) void action(entry);
  };

  const path: Item[] = [];
  for (let c: string | null = folder; c; ) {
    const f = live.find((i) => i.id === c);
    if (!f) break;
    path.unshift(f);
    c = f.parent;
  }

  const go = (id: string | null) => { setFolder(id); setSel([]); };
  const selectItem = (id: string, multi: boolean) => {
    setSel((current) =>
      multi
        ? current.includes(id)
          ? current.filter((selectedId) => selectedId !== id)
          : [...current, id]
        : current.includes(id) && current.length === 1
          ? []
          : [id],
    );
  };
  const openItem = (item: Item) => {
    if (item.kind === "folder") go(item.id);
    else inspect(item);
  };
  const handleContextMenu = (event: React.MouseEvent, item: Item) => {
    event.preventDefault();
    event.stopPropagation();
    if (!sel.includes(item.id)) setSel([item.id]);
    setMenu({ x: event.clientX, y: event.clientY });
  };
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

  const share = () => {
    if (!one) return;
    setShareDocumentId(one.id);
    setShareDocumentName(one.name);
    setShareOpen(true);
  };

  const paste = () => {
    if (!clip || clip.mode !== "cut") return;
    move(folder, clip.ids);
    setClip(null);
  };

  return (
    <div className="mx-auto flex h-full min-h-0 max-w-[1600px] flex-col overflow-visible rounded-3xl border border-white/80 bg-white/75 p-3 shadow-sm md:p-4" onClick={() => setMenu(null)} onContextMenu={() => setMenu(null)}>
      <div className="mb-3 shrink-0">
        <h1 className="text-[22px] font-semibold tracking-tight text-slate-900">
          Workspace
        </h1>
      </div>

      <div className="mb-2 flex shrink-0 items-center justify-between gap-3">
        <div className="inline-flex rounded-xl bg-black/[0.05] p-1" role="tablist" aria-label="Workspace resources">
          {(["mine", "shared"] as const).map((scope) => (
            <button
              key={scope}
              type="button"
              role="tab"
              aria-selected={tab === scope}
              onClick={() => {
                setTab(scope);
                go(null);
                setMenu(null);
              }}
              className={`rounded-lg px-4 py-2 text-sm font-medium transition ${
                tab === scope
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-500 hover:text-slate-800"
              }`}
            >
              {scope === "mine" ? "My Resources" : "Shared"}
            </button>
          ))}
        </div>
        <ProcessingQueue
          jobs={processingJobs}
          onCancel={(id) => runQueueAction(id, cancelUpload)}
          onRetry={(id) => runQueueAction(id, retryUpload)}
          inline
        />
      </div>

      <WorkspaceToolbar
        onNewFolder={newFolder}
        onUpload={() => file.current?.click()}
        onShare={share}
        canCreate={can}
        canShare={canShare}
        canEdit={canEditSelection}
        canMove={canMoveSelection}
        canDelete={canDeleteSelection}
        sortBy={sortBy}
        onSortByChange={setSortBy}
        sortDirection={sortDirection}
        onSortDirectionChange={setSortDirection}
        view={view}
        onViewChange={setView}
        kindFilter={kindFilter}
        onKindFilterChange={setKindFilter}
        sizeFilter={sizeFilter}
        onSizeFilterChange={setSizeFilter}
        detailsOpen={detailsOpen}
        onToggleDetails={() => setDetailsOpen((current) => !current)}
        selectedCount={selectedItems.length}
        onCut={() =>
          setClip({
            ids: selectedItems.map((item) => item.id),
            mode: "cut",
          })
        }
        onMove={(target) =>
          move(
            target,
            selectedItems.map((item) => item.id),
          )
        }
        moveTargets={folders.map(({ id, name }) => ({ id, name }))}
        onRename={rename}
        onDelete={() => {
          trash(selectedItems.map((item) => item.id));
          setSel([]);
        }}
      />

      <ShareDialog
        open={shareOpen}
        onClose={() => setShareOpen(false)}
        documentId={shareDocumentId ?? ""}
        documentName={shareDocumentName}
        userRole={role}
      />

      {clip && (
        <div className="mt-3">
          <Btn icon="clipboard" disabled={!canPaste} onClick={paste}>
            Paste {clip.ids.length}
          </Btn>
        </div>
      )}
      <input ref={file} type="file" multiple hidden onChange={(e) => { upload(e.target.files); e.target.value = ""; }} />

      <div className="mt-2 flex min-h-0 min-w-0 flex-1">
        <div className="min-h-0 min-w-0 flex-1">
          <section className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden">
            {path.length > 0 && (
              <nav aria-label="Breadcrumb" className="flex min-w-0 shrink-0 items-center gap-1.5 overflow-x-auto border-b border-slate-100 px-1 py-2 text-sm">
              <button className="shrink-0 text-slate-500 hover:text-slate-900" onClick={() => go(null)}>
                {tab === "mine" ? "My Resources" : "Shared with me"}
              </button>
              {path.map((item) => (
                <span key={item.id} className="flex min-w-0 shrink-0 items-center gap-1.5">
                  <Icon name="right" className="h-3.5 w-3.5 text-slate-300" />
                  <button className="max-w-40 truncate font-medium hover:underline" onClick={() => go(item.id)}>
                    {item.name}
                  </button>
                </span>
              ))}
              </nav>
            )}

            {loading ? (
              <div className="min-h-0 flex-1 space-y-3 overflow-auto p-6">
                {[0, 1, 2].map((n) => <div key={n} className="h-11 animate-pulse rounded-xl bg-slate-100" />)}
              </div>
            ) : rows.length === 0 ? (
              <div className="flex min-h-0 flex-1 flex-col items-center justify-center overflow-auto px-6 py-8 text-center text-sm text-slate-500">
                <div className="mx-auto mb-4 grid h-14 w-14 place-items-center rounded-2xl bg-slate-100 text-slate-400">
                  <Icon name="folder" className="h-7 w-7" />
                </div>
                <p className="text-base font-medium text-slate-700">
                  {scopedRows.length === 0
                    ? folder
                      ? "This folder is empty"
                      : tab === "mine"
                        ? "No resources yet"
                        : "No shared resources yet"
                    : "No items match these filters"}
                </p>
                <p className="mt-1">
                  {scopedRows.length === 0
                    ? "Upload a file or create a folder to get started."
                    : "Try changing the filters."}
                </p>
                {can && scopedRows.length === 0 && (
                  <div className="mt-5">
                    <Btn icon="upload" onClick={() => file.current?.click()}>Upload a file</Btn>
                  </div>
                )}
              </div>
            ) : (
              <div className={`h-0 min-h-0 flex-1 overflow-auto ${view === "tiles" ? "p-4" : "px-0 py-2"}`}>
                {view === "tiles" ? (
                  <WorkspaceTilesView
                    items={rows}
                    selectedIds={sel}
                    canMoveItem={canMoveItem}
                    onSelect={selectItem}
                    onOpen={openItem}
                    onContextMenu={handleContextMenu}
                    onDragStart={(item) => {
                      if (!sel.includes(item.id)) setSel([item.id]);
                    }}
                    onDrop={(target) => canMoveSelection && move(target, sel)}
                  />
                ) : view === "list" ? (
                  <WorkspaceListView
                    items={rows}
                    selectedIds={sel}
                    canMoveItem={canMoveItem}
                    onSelect={selectItem}
                    onOpen={openItem}
                    onContextMenu={handleContextMenu}
                    onDragStart={(item) => {
                      if (!sel.includes(item.id)) setSel([item.id]);
                    }}
                    onDrop={(target) => canMoveSelection && move(target, sel)}
                  />
                ) : (
                  <WorkspaceTableView
                    items={rows}
                    selectedIds={sel}
                    canMoveItem={canMoveItem}
                    onSelect={selectItem}
                    onOpen={openItem}
                    onContextMenu={handleContextMenu}
                    onDragStart={(item) => {
                      if (!sel.includes(item.id)) setSel([item.id]);
                    }}
                    onDrop={(target) => canMoveSelection && move(target, sel)}
                    sortBy={sortBy}
                    sortDirection={sortDirection}
                    onSort={(field) => {
                      if (sortBy === field) {
                        setSortDirection((current) =>
                          current === "asc" ? "desc" : "asc",
                        );
                      } else {
                        setSortBy(field);
                        setSortDirection("asc");
                      }
                    }}
                  />
                )}
              </div>
            )}
          </section>
        </div>
        <WorkspaceDetailsPanel
          open={detailsOpen}
          onClose={() => setDetailsOpen(false)}
          items={items}
          memberCount={memberCount}
          selectedItems={selectedItems}
          ownerNameFor={ownerNameFor}
          ownerNamesError={ownerNamesError}
        />
      </div>
      {menu && (
        <ul className="fixed z-40 w-48 rounded-2xl bg-white p-1.5 text-sm shadow-lg ring-1 ring-black/10" style={{ left: menu.x, top: menu.y }}>
          {[
            ["Open", () => (one?.kind === "folder" ? go(one.id) : one && inspect(one)), true],
            ["Rename", rename, canEditSelection],
            ["Cut", () => setClip({ ids: sel, mode: "cut" }), canMoveSelection],
            ["Copy", () => setClip({ ids: sel, mode: "copy" }), false],
            ["Details", () => setDetailsOpen(true), true],
            ["Delete", () => { trash(sel); setSel([]); }, canDeleteSelection],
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
