"use client";

import { Btn, Icon, IconName } from "@/components/ui";

export type WorkspaceSortField = "name" | "modified" | "size" | "type";
export type WorkspaceSortDirection = "asc" | "desc";
export type WorkspaceViewMode = "tiles" | "list" | "table";
export type WorkspaceKindFilter = "all" | "folder" | "file";
export type WorkspaceSizeFilter = "all" | "small" | "large";

type MenuOption = {
  label: string;
  selected: boolean;
  onSelect: () => void;
  disabled?: boolean;
};

type MenuProps = {
  label: string;
  icon: IconName;
  options: MenuOption[];
  iconOnly?: boolean;
  summaryClassName?: string;
};

function Menu({
  label,
  icon,
  options,
  iconOnly = false,
  summaryClassName = "",
}: MenuProps) {
  return (
    <details className="relative z-[60] shrink-0">
      <summary
        aria-label={label}
        title={label}
        className={`flex h-8 cursor-pointer list-none items-center rounded-lg text-xs font-medium text-slate-700 hover:bg-slate-100 [&::-webkit-details-marker]:hidden ${
          iconOnly ? "w-8 justify-center" : "gap-1.5 px-2.5"
        } ${summaryClassName}`}
      >
        <Icon name={icon} className="h-4 w-4 text-slate-500" />
        <span className={iconOnly ? "sr-only" : ""}>{label}</span>
        {!iconOnly && <Icon name="down" className="h-3 w-3 text-slate-400" />}
      </summary>
      <div className="absolute left-0 top-full z-[60] mt-1 min-w-44 rounded-xl border border-slate-200 bg-white p-1 shadow-lg">
        {options.map((option) => (
          <button
            key={option.label}
            type="button"
            aria-pressed={option.selected}
            disabled={option.disabled}
            onClick={(event) => {
              option.onSelect();
              event.currentTarget.closest("details")?.removeAttribute("open");
            }}
            className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-xs text-slate-700 hover:bg-slate-100 disabled:pointer-events-none disabled:opacity-40"
          >
            <span className="grid h-4 w-4 place-items-center text-blue-600">
              {option.selected && <Icon name="x" className="h-3 w-3" />}
            </span>
            {option.label}
          </button>
        ))}
      </div>
    </details>
  );
}

export type WorkspaceToolbarProps = {
  onNewFolder: () => void;
  onUpload: () => void;
  onShare: () => void;
  canCreate: boolean;
  canShare: boolean;
  canEdit: boolean;
  canMove: boolean;
  canDelete: boolean;
  sortBy: WorkspaceSortField;
  onSortByChange: (value: WorkspaceSortField) => void;
  sortDirection: WorkspaceSortDirection;
  onSortDirectionChange: (value: WorkspaceSortDirection) => void;
  view: WorkspaceViewMode;
  onViewChange: (value: WorkspaceViewMode) => void;
  kindFilter: WorkspaceKindFilter;
  onKindFilterChange: (value: WorkspaceKindFilter) => void;
  sizeFilter: WorkspaceSizeFilter;
  onSizeFilterChange: (value: WorkspaceSizeFilter) => void;
  detailsOpen: boolean;
  onToggleDetails: () => void;
  selectedCount: number;
  onCut: () => void;
  onMove: (targetId: string | null) => void;
  moveTargets: Array<{ id: string; name: string }>;
  onRename: () => void;
  onDelete: () => void;
};

export default function WorkspaceToolbar({
  onNewFolder,
  onUpload,
  onShare,
  canCreate,
  canShare,
  canEdit,
  canMove,
  canDelete,
  sortBy,
  onSortByChange,
  sortDirection,
  onSortDirectionChange,
  view,
  onViewChange,
  kindFilter,
  onKindFilterChange,
  sizeFilter,
  onSizeFilterChange,
  detailsOpen,
  onToggleDetails,
  selectedCount,
  onCut,
  onMove,
  moveTargets,
  onRename,
  onDelete,
}: WorkspaceToolbarProps) {
  return (
    <div className="shrink-0 space-y-2">
      <div className="flex flex-wrap items-center gap-1 border-b border-slate-100 pb-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1">
          <div className="ml-1 mr-1 flex shrink-0 items-center gap-1">
            <Menu
              label="New"
              icon="plus"
              summaryClassName="w-[125px] justify-center"
              options={[
                {
                  label: "Folder",
                  selected: false,
                  onSelect: onNewFolder,
                  disabled: !canCreate,
                },
                {
                  label: "File upload",
                  selected: false,
                  onSelect: onUpload,
                  disabled: !canCreate,
                },
              ]}
            />
            <div className="flex items-center gap-1">
              <Btn
                disabled={!canCreate}
                icon="upload"
                onClick={onUpload}
              >
                Upload
              </Btn>
              <Btn
                disabled={!canShare}
                icon="share"
                onClick={onShare}
                title="Share selected document"
              >
                Share
              </Btn>
            </div>
          </div>
          <span
            aria-hidden="true"
            className="mx-2 h-5 shrink-0 border-l border-slate-200"
          />
          <Menu
            label="Sort"
            icon="sort"
            iconOnly
            options={[
              {
                label: "Name",
                selected: sortBy === "name",
                onSelect: () => onSortByChange("name"),
              },
              {
                label: "Date modified",
                selected: sortBy === "modified",
                onSelect: () => onSortByChange("modified"),
              },
              {
                label: "Size",
                selected: sortBy === "size",
                onSelect: () => onSortByChange("size"),
              },
              {
                label: "Type",
                selected: sortBy === "type",
                onSelect: () => onSortByChange("type"),
              },
              {
                label: "Ascending",
                selected: sortDirection === "asc",
                onSelect: () => onSortDirectionChange("asc"),
              },
              {
                label: "Descending",
                selected: sortDirection === "desc",
                onSelect: () => onSortDirectionChange("desc"),
              },
            ]}
          />
          <Menu
            label="View"
            icon="grid"
            iconOnly
            options={[
              {
                label: "Tiles",
                selected: view === "tiles",
                onSelect: () => onViewChange("tiles"),
              },
              {
                label: "List",
                selected: view === "list",
                onSelect: () => onViewChange("list"),
              },
              {
                label: "Table",
                selected: view === "table",
                onSelect: () => onViewChange("table"),
              },
            ]}
          />
          <div className="ml-2 shrink-0">
            <Menu
              label="Filter"
              icon="filter"
              iconOnly
              options={[
                {
                  label: "All items",
                  selected: kindFilter === "all",
                  onSelect: () => onKindFilterChange("all"),
                },
                {
                  label: "Folders only",
                  selected: kindFilter === "folder",
                  onSelect: () => onKindFilterChange("folder"),
                },
                {
                  label: "Files only",
                  selected: kindFilter === "file",
                  onSelect: () => onKindFilterChange("file"),
                },
                {
                  label: "Any size",
                  selected: sizeFilter === "all",
                  onSelect: () => onSizeFilterChange("all"),
                },
                {
                  label: "Under 1 MB",
                  selected: sizeFilter === "small",
                  onSelect: () => onSizeFilterChange("small"),
                },
                {
                  label: "1 MB and over",
                  selected: sizeFilter === "large",
                  onSelect: () => onSizeFilterChange("large"),
                },
              ]}
            />
          </div>
        </div>
        <button
          type="button"
          aria-pressed={detailsOpen}
          onClick={onToggleDetails}
          className={`ml-auto flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-3 text-xs font-medium ${
            detailsOpen
              ? "bg-blue-50 text-blue-700"
              : "text-slate-600 hover:bg-slate-100"
          }`}
        >
          <Icon name="info" className="h-4 w-4" />
          Details
        </button>
      </div>
      {selectedCount > 0 && (
        <div className="flex flex-wrap items-center gap-1 border-b border-slate-100 pb-2">
          <span className="mr-1 text-xs font-medium text-slate-500">
            {selectedCount} selected
          </span>
          <Btn disabled={!canMove} icon="scissors" onClick={onCut}>
            Cut
          </Btn>
          <Btn
            disabled
            title="Copy is not supported by the backend yet"
            icon="copy"
          >
            Copy
          </Btn>
          <select
            aria-label="Move selected items"
            disabled={!canMove}
            value=""
            onChange={(event) =>
              onMove(event.target.value === "root" ? null : event.target.value)
            }
            className="h-8 rounded-full bg-black/[0.05] px-3 text-xs font-medium text-slate-800 outline-none disabled:pointer-events-none disabled:opacity-40"
          >
            <option value="" disabled>Move</option>
            <option value="root">Root</option>
            {moveTargets.map((target) => (
              <option key={target.id} value={target.id}>
                {target.name}
              </option>
            ))}
          </select>
          <Btn
            disabled={!canEdit || selectedCount !== 1}
            icon="edit"
            onClick={onRename}
          >
            Rename
          </Btn>
          <Btn disabled={!canDelete} danger icon="trash" onClick={onDelete}>
            Delete
          </Btn>
        </div>
      )}
    </div>
  );
}
