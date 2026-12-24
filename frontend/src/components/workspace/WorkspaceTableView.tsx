"use client";

import { glyph, StatusBadge, td, th } from "@/components/ui";
import type { Item } from "@/lib/types";
import type {
  WorkspaceSortDirection,
  WorkspaceSortField,
} from "./WorkspaceToolbar";

const compactTd = `${td} !py-2`;

export type WorkspaceItemViewProps = {
  items: Item[];
  selectedIds: string[];
  canMoveItem: (item: Item) => boolean;
  onSelect: (id: string, multi: boolean) => void;
  onOpen: (item: Item) => void;
  onContextMenu: (event: React.MouseEvent, item: Item) => void;
  onDragStart: (item: Item) => void;
  onDrop: (targetId: string | null) => void;
};

type Props = WorkspaceItemViewProps & {
  sortBy: WorkspaceSortField;
  sortDirection: WorkspaceSortDirection;
  onSort: (field: WorkspaceSortField) => void;
};

const COLUMNS: [WorkspaceSortField, string][] = [
  ["name", "Name"],
  ["modified", "Date modified"],
  ["size", "Size"],
];

export default function WorkspaceTableView({
  items,
  selectedIds,
  canMoveItem,
  onSelect,
  onOpen,
  onContextMenu,
  onDragStart,
  onDrop,
  sortBy,
  sortDirection,
  onSort,
}: Props) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[620px] whitespace-nowrap text-left">
        <thead className="border-b border-slate-100">
          <tr>
            <th className="w-10" />
            {COLUMNS.map(([field, label]) => (
              <th
                key={field}
                aria-sort={
                  sortBy === field
                    ? sortDirection === "asc"
                      ? "ascending"
                      : "descending"
                    : undefined
                }
                className={th}
              >
                <button
                  type="button"
                  onClick={() => onSort(field)}
                  className={sortBy === field ? "text-blue-700" : ""}
                >
                  {label}
                  {sortBy === field
                    ? sortDirection === "asc"
                      ? " ↑"
                      : " ↓"
                    : ""}
                </button>
              </th>
            ))}
            <th className={th}>Status</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, index) => {
            const selected = selectedIds.includes(item.id);
            return (
              <tr
                key={item.id}
                draggable={canMoveItem(item)}
                onDragStart={() => onDragStart(item)}
                onDragOver={(event) => {
                  if (item.kind === "folder") event.preventDefault();
                }}
                onDrop={() => {
                  if (item.kind === "folder") onDrop(item.id);
                }}
                onClick={(event) =>
                  onSelect(item.id, event.ctrlKey || event.metaKey)
                }
                onDoubleClick={() => onOpen(item)}
                onContextMenu={(event) => onContextMenu(event, item)}
                className={`cursor-default border-b border-slate-50 transition-colors last:border-0 ${
                  item.kind === "file" &&
                  items[index - 1]?.kind === "folder"
                    ? "border-t-2 border-t-slate-200"
                    : ""
                } ${
                  selected ? "bg-blue-50/70" : "hover:bg-slate-50/70"
                }`}
              >
                <td className="pl-3">
                  <input
                    type="checkbox"
                    aria-label={`Select ${item.name}`}
                    checked={selected}
                    onClick={(event) => event.stopPropagation()}
                    onChange={() => onSelect(item.id, true)}
                    className="h-3.5 w-3.5 accent-blue-600"
                  />
                </td>
                <td className={`${compactTd} max-w-[260px] font-medium`}>
                  {item.kind === "folder" ? (
                    <button
                      type="button"
                      onClick={(event) => {
                        if (event.ctrlKey || event.metaKey) return;
                        event.stopPropagation();
                        onOpen(item);
                      }}
                      aria-label={`Open folder ${item.name}`}
                      className="flex min-w-0 items-center gap-1.5 text-left hover:text-blue-700 hover:underline"
                    >
                      {glyph("folder")}
                      <span className="truncate" title={item.name}>
                        {item.name}
                      </span>
                    </button>
                  ) : (
                    <span className="flex min-w-0 items-start gap-1">
                      {glyph(item.ext)}
                      <span className="min-w-0">
                        <span className="block truncate" title={item.name}>
                          {item.name}
                        </span>
                        {item.grantedPermission && (
                          <span className="block max-w-[320px] truncate text-[11px] font-normal text-slate-500">
                            From {item.originalOrganizationName} · {item.sharedBy} · {item.grantedPermission} · {item.accessStatus}
                          </span>
                        )}
                      </span>
                    </span>
                  )}
                </td>
                <td className={`${compactTd} text-slate-500`}>{item.modified}</td>
                <td className={`${compactTd} text-slate-500`}>{item.size ?? "—"}</td>
                <td className={compactTd}>
                  <StatusBadge s={item.status} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
