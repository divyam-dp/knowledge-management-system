"use client";

import { glyph, StatusBadge } from "@/components/ui";
import type { Item } from "@/lib/types";
import type { WorkspaceItemViewProps } from "./WorkspaceTableView";

export default function WorkspaceTilesView({
  items,
  selectedIds,
  canEdit,
  onSelect,
  onOpen,
  onContextMenu,
  onDragStart,
  onDrop,
}: WorkspaceItemViewProps) {
  const folders = items.filter((item) => item.kind === "folder");
  const documents = items.filter((item) => item.kind === "file");

  const renderItem = (item: Item) => {
    const selected = selectedIds.includes(item.id);
    return (
      <li
        key={item.id}
        draggable={canEdit}
        onClick={(event) =>
          onSelect(item.id, event.ctrlKey || event.metaKey)
        }
        onDragStart={() => onDragStart(item)}
        onDragOver={(event) => {
          if (item.kind === "folder") event.preventDefault();
        }}
        onDrop={() => {
          if (item.kind === "folder") onDrop(item.id);
        }}
        onContextMenu={(event) => onContextMenu(event, item)}
        className={`relative rounded-2xl bg-white p-3 shadow-sm ring-1 transition ${
          selected
            ? "bg-blue-50/70 ring-blue-300"
            : "ring-black/5 hover:bg-slate-50"
        }`}
      >
        <input
          type="checkbox"
          aria-label={`Select ${item.name}`}
          checked={selected}
          onClick={(event) => event.stopPropagation()}
          onChange={() => onSelect(item.id, true)}
          className="absolute right-3 top-3 h-3.5 w-3.5 accent-blue-600"
        />
        <div className="flex min-w-0 items-center gap-2 pr-6">
          <button
            type="button"
            onDoubleClick={() => onOpen(item)}
            className="flex min-w-0 flex-1 items-center gap-3 text-left"
          >
            <span
              className={`grid h-10 w-10 shrink-0 place-items-center rounded-xl ${
                item.kind === "folder" ? "bg-amber-50" : "bg-red-50"
              }`}
            >
              {glyph(item.kind === "folder" ? "folder" : item.ext, true)}
            </span>
            <span className="min-w-0 truncate text-sm font-medium text-slate-900">
              {item.name}
            </span>
          </button>
          {item.status && (
            <span className="shrink-0">
              <StatusBadge s={item.status} />
            </span>
          )}
        </div>
        <p className="mt-1 truncate pl-[52px] text-xs text-slate-500">
          {item.kind === "folder"
            ? item.modified
            : [item.size, item.modified].filter(Boolean).join(" · ") || "—"}
        </p>
      </li>
    );
  };

  return (
    <div className="space-y-4">
      {folders.length > 0 && (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {folders.map(renderItem)}
        </ul>
      )}
      {folders.length > 0 && documents.length > 0 && (
        <div role="separator" className="border-t border-slate-200" />
      )}
      {documents.length > 0 && (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {documents.map(renderItem)}
        </ul>
      )}
    </div>
  );
}
