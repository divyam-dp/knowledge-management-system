"use client";

import { glyph, StatusBadge } from "@/components/ui";
import type { WorkspaceItemViewProps } from "./WorkspaceTableView";

export default function WorkspaceListView({
  items,
  selectedIds,
  canMoveItem,
  onSelect,
  onOpen,
  onContextMenu,
  onDragStart,
  onDrop,
}: WorkspaceItemViewProps) {
  const folders = items.filter((item) => item.kind === "folder");
  const files = items.filter((item) => item.kind === "file");

  const bindItemEvents = (item: (typeof items)[number]) => ({
    draggable: canMoveItem(item),
    onClick: (event: React.MouseEvent) =>
      onSelect(item.id, event.ctrlKey || event.metaKey),
    onDragStart: () => onDragStart(item),
    onDragOver: (event: React.DragEvent) => {
      if (item.kind === "folder") event.preventDefault();
    },
    onDrop: () => {
      if (item.kind === "folder") onDrop(item.id);
    },
    onContextMenu: (event: React.MouseEvent) => onContextMenu(event, item),
  });

  const folderTiles = folders.map((item) => {
    const selected = selectedIds.includes(item.id);
    return (
      <li
        key={item.id}
        {...bindItemEvents(item)}
        className={`flex min-w-0 cursor-pointer items-center gap-3 rounded-2xl border p-3 transition-colors ${
          selected
            ? "border-blue-300 bg-blue-50/70"
            : "border-slate-200 bg-slate-50 hover:bg-slate-100"
        }`}
      >
        <input
          type="checkbox"
          aria-label={`Select ${item.name}`}
          checked={selected}
          onClick={(event) => event.stopPropagation()}
          onChange={() => onSelect(item.id, true)}
          className="h-3.5 w-3.5 shrink-0 accent-blue-600"
        />
        <button
          type="button"
          onClick={(event) => {
            if (event.ctrlKey || event.metaKey) return;
            event.stopPropagation();
            onOpen(item);
          }}
          onDoubleClick={() => onOpen(item)}
          aria-label={`Open folder ${item.name}`}
          className="flex min-w-0 flex-1 items-center gap-2 text-left"
        >
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-amber-100">
            {glyph("folder")}
          </span>
          <span className="min-w-0">
            <span className="block truncate text-sm font-medium text-slate-900">
              {item.name}
            </span>
            <span className="block truncate text-[11px] text-slate-500">
              {item.modified}
            </span>
          </span>
        </button>
      </li>
    );
  });

  const fileRows = files.map((item) => {
    const selected = selectedIds.includes(item.id);
    return (
      <li
        key={item.id}
        {...bindItemEvents(item)}
        className={`flex min-w-0 items-center gap-3 px-3 py-2 transition-colors ${
          selected ? "bg-blue-50/70" : "hover:bg-slate-50"
        }`}
      >
        <input
          type="checkbox"
          aria-label={`Select ${item.name}`}
          checked={selected}
          onClick={(event) => event.stopPropagation()}
          onChange={() => onSelect(item.id, true)}
          className="h-3.5 w-3.5 shrink-0 accent-blue-600"
        />
        <button
          type="button"
          onDoubleClick={() => onOpen(item)}
          className="flex min-w-0 flex-1 items-center gap-3 text-left"
        >
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-red-50">
            {glyph(item.ext)}
          </span>
          <span className="min-w-0">
            <span className="block truncate text-sm font-medium text-slate-900">
              {item.name}
            </span>
            <span className="block truncate text-[11px] text-slate-500">
              {[item.size, item.modified].filter(Boolean).join(" · ") || "—"}
            </span>
            {item.grantedPermission && (
              <span className="block truncate text-[11px] text-slate-500">
                From {item.originalOrganizationName} · Shared by {item.sharedBy} · {item.grantedPermission} · {item.accessStatus}
              </span>
            )}
          </span>
        </button>
        <span className="shrink-0">
          <StatusBadge s={item.status} />
        </span>
      </li>
    );
  });

  return (
    <div className="space-y-5">
      {folders.length > 0 && (
        <section>
          <h2 className="mb-2 text-xs font-medium text-slate-600">Folders</h2>
          <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {folderTiles}
          </ul>
        </section>
      )}
      {files.length > 0 && (
        <section>
          <h2 className="mb-2 text-xs font-medium text-slate-600">Documents</h2>
          <ul className="divide-y divide-slate-100 overflow-hidden rounded-2xl border border-slate-200 bg-white">
            {fileRows}
          </ul>
        </section>
      )}
    </div>
  );
}
