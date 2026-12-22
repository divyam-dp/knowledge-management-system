"use client";
import {
  createContext,
  ReactNode,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { apiRequest, apiRequestBlob, ApiError } from "./api";
import { useAuth } from "./auth";
import type {
  DocumentDto,
  FolderDto,
  FolderListDto,
  Item,
  PaginatedDocumentsDto,
  Status,
} from "./types";

const DOCUMENT_PAGE_SIZE = 100;

function toMessage(err: unknown, fallback: string): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function formatSize(bytes?: number): string | undefined {
  if (typeof bytes !== "number" || !Number.isFinite(bytes)) return undefined;
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value >= 10 ? 0 : 1)} ${units[unit]}`;
}

function extensionOf(name: string): string {
  const index = name.lastIndexOf(".");
  if (index <= 0 || index === name.length - 1) return "file";
  return name.slice(index + 1).toLowerCase();
}

function mapProcessingStatus(status?: string): Status | undefined {
  if (!status) return undefined;
  const value = status.toLowerCase();
  if (value === "completed" || value === "indexed" || value === "ready") {
    return "Indexed";
  }
  if (value === "pending" || value === "processing" || value === "queued") {
    return "Processing";
  }
  return undefined;
}

function folderToItem(folder: FolderDto, deleted = false): Item {
  return {
    id: folder.id,
    name: folder.name,
    kind: "folder",
    parent: folder.parent_folder_id ?? null,
    scope: "mine",
    owner: folder.created_by,
    modified: formatDate(folder.updated_at),
    deleted: deleted
      ? { by: "—", at: folder.deleted_at ? formatDate(folder.deleted_at) : "—" }
      : undefined,
  };
}

function documentToItem(document: DocumentDto, deleted = false): Item {
  return {
    id: document.id,
    name: document.name,
    kind: "file",
    ext: extensionOf(document.name),
    size: formatSize(document.size),
    parent: document.folder_id ?? null,
    scope: "mine",
    owner: document.created_by,
    modified: formatDate(document.created_at),
    status: mapProcessingStatus(document.processing_status),
    deleted: deleted
      ? {
          by: "—",
          at: document.deleted_at ? formatDate(document.deleted_at) : "—",
        }
      : undefined,
  };
}

async function fetchAllDocuments(token: string | null): Promise<DocumentDto[]> {
  const documents: DocumentDto[] = [];
  let page = 1;

  for (;;) {
    const data = await apiRequest<PaginatedDocumentsDto>(
      `/documents/?page=${page}&limit=${DOCUMENT_PAGE_SIZE}`,
      { token },
    );
    const items = Array.isArray(data?.items) ? data.items : [];
    documents.push(...items);

    const totalPages = data?.pagination?.total_pages ?? 1;
    if (page >= totalPages || items.length === 0) break;
    page += 1;
  }

  return documents;
}

async function fetchDeletedDocuments(token: string | null): Promise<DocumentDto[]> {
  const documents: DocumentDto[] = [];
  let page = 1;

  for (;;) {
    const data = await apiRequest<PaginatedDocumentsDto>(
      `/documents/bin?page=${page}&limit=${DOCUMENT_PAGE_SIZE}`,
      { token },
    );
    const items = Array.isArray(data?.items) ? data.items : [];
    documents.push(...items);

    const totalPages = data?.pagination?.total_pages ?? 1;
    if (page >= totalPages || items.length === 0) break;
    page += 1;
  }

  return documents;
}

async function fetchAllFolders(token: string | null): Promise<FolderDto[]> {
  // The folder API only lists one parent level at a time, so walk the tree
  // breadth-first starting from the root.
  const folders: FolderDto[] = [];
  const seen = new Set<string>();
  const queue: (string | null)[] = [null];

  while (queue.length > 0) {
    const parent = queue.shift() ?? null;
    const query =
      parent === null ? "" : `?parent_folder_id=${encodeURIComponent(parent)}`;
    const data = await apiRequest<FolderListDto>(`/folders/${query}`, { token });
    const items = Array.isArray(data?.items) ? data.items : [];

    for (const folder of items) {
      if (seen.has(folder.id)) continue;
      seen.add(folder.id);
      folders.push(folder);
      queue.push(folder.id);
    }
  }

  return folders;
}

async function fetchDeletedFolders(token: string | null): Promise<FolderDto[]> {
  const data = await apiRequest<FolderListDto>("/folders/bin", { token });
  return Array.isArray(data?.items) ? data.items : [];
}

interface Ctx {
  items: Item[];
  inspected: Item | null;
  loading: boolean;
  error: string | null;
  clearError: () => void;
  inspect: (i: Item | null) => void;
  refresh: () => Promise<void>;
  createFolder: (name: string, parentId: string | null) => Promise<void>;
  uploadFiles: (files: FileList | File[], parentId: string | null) => Promise<void>;
  rename: (item: Item, name: string) => Promise<void>;
  move: (ids: string[], parentId: string | null) => Promise<void>;
  download: (item: Item) => Promise<void>;
  /** @deprecated use `rename`/`move` directly. Kept for existing call sites. */
  update: (ids: string[], patch: Partial<Item>) => void;
  trash: (ids: string[]) => void;
  restore: (ids: string[]) => void;
  purge: (ids: string[]) => Promise<void>;
  /** @deprecated use `createFolder`/`uploadFiles` directly. */
  add: (i: Item) => void;
}

const KMS = createContext<Ctx | null>(null);

export function KMSProvider({ children }: { children: ReactNode }) {
  const { token, user } = useAuth();
  const organizationId = user?.organization_id ?? null;

  const [items, setItems] = useState<Item[]>([]);
  const [inspected, inspect] = useState<Item | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef(0);

  const load = useCallback(async () => {
    const currentRequest = ++requestId.current;

    if (!token || !organizationId) {
      setItems([]);
      setError(null);
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);

    const errors: string[] = [];
    let folders: FolderDto[] = [];
    let documents: DocumentDto[] = [];
    let deletedFolders: FolderDto[] = [];
    let deletedDocuments: DocumentDto[] = [];

    try {
      [folders, documents] = await Promise.all([
        fetchAllFolders(token),
        fetchAllDocuments(token),
      ]);
    } catch (err) {
      errors.push(toMessage(err, "Unable to load documents and folders."));
    }

    try {
      [deletedFolders, deletedDocuments] = await Promise.all([
        fetchDeletedFolders(token),
        fetchDeletedDocuments(token),
      ]);
    } catch (err) {
      errors.push(toMessage(err, "Unable to load the recycle bin."));
    }

    if (currentRequest !== requestId.current) return;

    const mapped: Item[] = [
      ...folders.map((folder) => folderToItem(folder)),
      ...documents.map((document) => documentToItem(document)),
      ...deletedFolders.map((folder) => folderToItem(folder, true)),
      ...deletedDocuments.map((document) => documentToItem(document, true)),
    ];

    setItems(mapped);
    setLoading(false);
    setError(errors.length > 0 ? errors.join(" ") : null);
  }, [organizationId, token]);

  useEffect(() => {
    queueMicrotask(() => {
      void load();
    });
  }, [load]);

  const createFolder = useCallback(
    async (name: string, parentId: string | null) => {
      const trimmed = name.trim();
      if (!token) {
        setError("You must be signed in to create a folder.");
        return;
      }
      if (!trimmed) {
        setError("Folder name cannot be empty.");
        return;
      }
      try {
        await apiRequest<FolderDto>("/folders/", {
          method: "POST",
          token,
          body: JSON.stringify({ name: trimmed, parent_folder_id: parentId }),
        });
        await load();
      } catch (err) {
        setError(toMessage(err, "Unable to create the folder."));
      }
    },
    [load, token],
  );

  const uploadFiles = useCallback(
    async (files: FileList | File[], parentId: string | null) => {
      if (!token) {
        setError("You must be signed in to upload files.");
        return;
      }

      const list = Array.from(files);
      if (list.length === 0) return;

      const failures: string[] = [];

      for (const file of list) {
        try {
          const form = new FormData();
          form.append("file", file);
          const document = await apiRequest<DocumentDto>("/documents/upload", {
            method: "POST",
            token,
            body: form,
          });

          // Uploads always land at the root, so move into the target folder
          // when the caller asked for one.
          if (parentId && document?.id) {
            await apiRequest<DocumentDto>(`/documents/${document.id}/move`, {
              method: "PATCH",
              token,
              body: JSON.stringify({ folder_id: parentId }),
            });
          }
        } catch (err) {
          failures.push(toMessage(err, `Unable to upload "${file.name}".`));
        }
      }

      await load();
      if (failures.length > 0) setError(failures.join(" "));
    },
    [load, token],
  );

  const rename = useCallback(
    async (item: Item, name: string) => {
      if (!token) {
        setError("You must be signed in to rename this item.");
        return;
      }
      const trimmed = name.trim();
      if (!trimmed) {
        setError("Name cannot be empty.");
        return;
      }
      try {
        if (item.kind === "folder") {
          await apiRequest<FolderDto>(`/folders/${item.id}/rename`, {
            method: "PATCH",
            token,
            body: JSON.stringify({ name: trimmed }),
          });
        } else {
          // The document rename endpoint resolves the target by current name.
          await apiRequest<DocumentDto>(
            `/documents/by-name/rename?name=${encodeURIComponent(item.name)}`,
            {
              method: "PATCH",
              token,
              body: JSON.stringify({ name: trimmed }),
            },
          );
        }
        await load();
      } catch (err) {
        setError(toMessage(err, "Unable to rename this item."));
      }
    },
    [load, token],
  );

  const move = useCallback(
    async (ids: string[], parentId: string | null) => {
      if (!token) {
        setError("You must be signed in to move items.");
        return;
      }

      const failures: string[] = [];

      for (const id of ids) {
        const item = items.find((candidate) => candidate.id === id);
        if (!item) continue;

        if (item.kind === "folder") {
          failures.push(
            `"${item.name}" cannot be moved because the backend has no folder-move endpoint.`,
          );
          continue;
        }

        try {
          await apiRequest<DocumentDto>(`/documents/${id}/move`, {
            method: "PATCH",
            token,
            body: JSON.stringify({ folder_id: parentId }),
          });
        } catch (err) {
          failures.push(toMessage(err, `Unable to move "${item.name}".`));
        }
      }

      await load();
      if (failures.length > 0) setError([...new Set(failures)].join(" "));
    },
    [items, load, token],
  );

  const download = useCallback(
    async (item: Item) => {
      if (!token) {
        setError("You must be signed in to download files.");
        return;
      }
      if (item.kind !== "file") {
        setError("Folders cannot be downloaded.");
        return;
      }
      try {
        const blob = await apiRequestBlob(`/documents/${item.id}/download`, {
          token,
        });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = item.name;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
      } catch (err) {
        setError(toMessage(err, `Unable to download "${item.name}".`));
      }
    },
    [token],
  );

  const trash = useCallback(
    async (ids: string[]) => {
      if (!token) {
        setError("You must be signed in to delete items.");
        return;
      }

      const failures: string[] = [];

      for (const id of ids) {
        const item = items.find((candidate) => candidate.id === id);
        if (!item) continue;
        try {
          if (item.kind === "folder") {
            await apiRequest(`/folders/${id}`, { method: "DELETE", token });
          } else {
            await apiRequest(`/documents/${id}`, { method: "DELETE", token });
          }
        } catch (err) {
          failures.push(toMessage(err, `Unable to delete "${item.name}".`));
        }
      }

      inspect(null);
      await load();
      if (failures.length > 0) setError([...new Set(failures)].join(" "));
    },
    [items, load, token],
  );

  const restore = useCallback(
    async (ids: string[]) => {
      if (!token) {
        setError("You must be signed in to restore items.");
        return;
      }

      const failures: string[] = [];

      for (const id of ids) {
        const item = items.find((candidate) => candidate.id === id);
        if (!item) continue;
        try {
          if (item.kind === "folder") {
            await apiRequest<FolderDto>(`/folders/bin/${id}/restore`, {
              method: "POST",
              token,
            });
          } else {
            await apiRequest(
              `/documents/bin/by-name/restore?name=${encodeURIComponent(item.name)}`,
              { method: "POST", token },
            );
          }
        } catch (err) {
          failures.push(toMessage(err, `Unable to restore "${item.name}".`));
        }
      }

      await load();
      if (failures.length > 0) setError([...new Set(failures)].join(" "));
    },
    [items, load, token],
  );

  const purge = useCallback(
    async (ids: string[]) => {
      if (!token) {
        setError("You must be signed in to permanently delete items.");
        return;
      }

      const failures: string[] = [];
      const pending = Array.from(new Set(ids));

      for (const id of pending) {
        const item = items.find((candidate) => candidate.id === id);
        if (!item) continue;
        try {
          if (item.kind === "folder") {
            await apiRequest(`/folders/bin/${encodeURIComponent(id)}/permanent`, {
              method: "DELETE",
              token,
            });
          } else {
            await apiRequest(`/documents/bin/${encodeURIComponent(item.id)}/permanent`, {
              method: "DELETE",
              token,
            });
          }
        } catch (err) {
          failures.push(toMessage(err, `Unable to permanently delete "${item.name}".`));
        }
      }

      await load();
      if (failures.length > 0) setError([...new Set(failures)].join(" "));
    },
    [items, load, token],
  );

  const update = useCallback(
    (ids: string[], patch: Partial<Item>) => {
      if (patch.name !== undefined && ids.length === 1) {
        const item = items.find((candidate) => candidate.id === ids[0]);
        if (item) void rename(item, String(patch.name));
        return;
      }
      if ("parent" in patch) {
        void move(ids, patch.parent ?? null);
        return;
      }
      setError("This change is not supported by the backend.");
    },
    [items, move, rename],
  );

  const add = useCallback(
    (item: Item) => {
      if (item.kind === "folder") {
        void createFolder(item.name, item.parent ?? null);
        return;
      }
      setError(
        "File uploads must use uploadFiles() so the binary is sent to the API.",
      );
    },
    [createFolder],
  );

  const clearError = useCallback(() => setError(null), []);

  const value: Ctx = {
    items,
    inspected,
    loading,
    error,
    clearError,
    inspect,
    refresh: load,
    createFolder,
    uploadFiles,
    rename,
    move,
    download,
    update,
    trash,
    restore,
    purge,
    add,
  };

  return <KMS.Provider value={value}>{children}</KMS.Provider>;
}

export function useKMS() {
  const context = useContext(KMS);
  if (!context) throw new Error("useKMS must be used inside KMSProvider");
  return context;
}
