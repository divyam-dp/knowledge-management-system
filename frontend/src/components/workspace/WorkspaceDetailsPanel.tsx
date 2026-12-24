"use client";

import type { Item } from "@/lib/types";
import { Icon } from "@/components/ui";

type Props = {
  open: boolean;
  onClose: () => void;
  items: Item[];
  memberCount: number | null;
  selectedItems?: Item[];
  ownerNameFor: (ownerId: string) => string;
  ownerNamesError: string | null;
};

export default function WorkspaceDetailsPanel({
  open,
  onClose,
  items,
  memberCount,
  selectedItems = [],
  ownerNameFor,
  ownerNamesError,
}: Props) {
  const formatDate = (value?: string) => {
    if (!value) return "—";
    const date = new Date(value);
    return Number.isNaN(date.getTime())
      ? "—"
      : date.toLocaleDateString(undefined, {
          year: "numeric",
          month: "short",
          day: "numeric",
        });
  };
  const activeItems = items.filter((item) => !item.deleted);
  const stats: [string, number | string][] = [
    ["Documents", activeItems.filter((item) => item.kind === "file").length],
    ["Folders", activeItems.filter((item) => item.kind === "folder").length],
    ["Members", memberCount ?? "—"],
    ["In recycle bin", items.filter((item) => item.deleted).length],
  ];
  const selectedItem =
    selectedItems.length === 1 ? selectedItems[0] : undefined;
  const sharedDetails: [string, string][] = selectedItem?.grantedPermission
    ? [
        ["Original organization", selectedItem.originalOrganizationName ?? "—"],
        ["Shared by", selectedItem.sharedBy ?? "—"],
        ["Permission", selectedItem.grantedPermission],
        ["Shared on", formatDate(selectedItem.sharedAt)],
        ["Access status", selectedItem.accessStatus ?? "—"],
      ]
    : [];
  const details: [string, string][] = selectedItem
    ? [
        ["Name", selectedItem.name],
        [
          "Type",
          selectedItem.kind === "folder"
            ? "Folder"
            : selectedItem.ext?.toUpperCase() ?? "File",
        ],
        ["Size", selectedItem.kind === "folder" ? "—" : selectedItem.size ?? "—"],
        ["Modified", selectedItem.modified],
        ["Owner", ownerNameFor(selectedItem.owner)],
        ["Status", selectedItem.status ?? "—"],
        ...sharedDetails,
      ]
    : [
        ["Selected", `${selectedItems.length} items`],
        [
          "Folders",
          selectedItems.filter((item) => item.kind === "folder").length.toString(),
        ],
        [
          "Files",
          selectedItems.filter((item) => item.kind === "file").length.toString(),
        ],
      ];

  return (
        <>
          <button
            type="button"
            aria-label="Close details panel"
            aria-hidden={!open}
            disabled={!open}
            tabIndex={open ? 0 : -1}
            onClick={onClose}
            className={`fixed inset-0 z-[60] bg-slate-950/20 transition-opacity duration-300 ${
              open ? "opacity-100" : "pointer-events-none opacity-0"
            }`}
          />
          <aside
            role="complementary"
            aria-label="Details panel"
            aria-hidden={!open}
            className={`fixed bottom-0 right-0 top-16 z-[70] w-80 max-w-[calc(100vw-1rem)] overflow-y-auto rounded-l-2xl border-l border-slate-200 bg-white p-4 shadow-xl transition-transform duration-300 ease-in-out ${
              open
                ? "translate-x-0"
                : "pointer-events-none translate-x-full"
            }`}
          >
            <div className="flex items-start justify-between gap-3">
              <h2 className="text-sm font-semibold text-slate-900">
                {selectedItems.length > 0
                  ? selectedItem
                    ? "Selected item"
                    : "Selection details"
                  : "Workspace details"}
              </h2>
              <button
                type="button"
                aria-label="Close details panel"
                tabIndex={open ? 0 : -1}
                onClick={onClose}
                className="grid h-7 w-7 shrink-0 place-items-center rounded-full text-slate-500 hover:bg-slate-100"
              >
                <Icon name="x" className="h-4 w-4" />
              </button>
            </div>
            <dl className="mt-3 divide-y divide-slate-100">
              {(selectedItems.length > 0 ? details : stats).map(([label, value]) => (
                <div key={label} className="flex items-center justify-between gap-3 py-2">
                  <dt className="truncate text-xs text-slate-500">{label}</dt>
                  <dd className="shrink-0 text-sm font-semibold text-slate-900">
                    {value}
                  </dd>
                </div>
              ))}
            </dl>
            {selectedItem && ownerNamesError && (
              <p role="alert" className="mt-3 text-xs text-rose-700">
                Owner names could not be loaded: {ownerNamesError}
              </p>
            )}
          </aside>
        </>
  );
}
