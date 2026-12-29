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
import { Icon } from "../components/ui";
import { useAuth } from "./auth";
import type {
  DocumentDto,
  FolderDto,
  FolderListDto,
  Item,
  PaginatedDocumentsDto,
  SharedDocumentDto,
  Status,
  UploadQueueEntry,
} from "./types";

const DOCUMENT_PAGE_SIZE = 100;

function toMessage(err: unknown, fallback: string): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

function formatDate(value?: string | null): string {
  if (!value) return "ΓÇö";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "ΓÇö";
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

function mapProcessingStatus(
  status?: string,
  chunkCount?: number,
): Status | undefined {
  if (!status) return undefined;
  const value = status.toLowerCase();
  if (value === "failed") return "Failed";
  if (value === "cancelled") return "Failed";
  if (value === "pending" || value === "processing" || value === "queued") {
    return "Processing";
  }
  if (
    value === "completed" ||
    value === "indexed" ||
    value === "ready"
  ) {
    // Backend "completed" means processing finished. Show Indexed when chunks
    // are verified; otherwise still show Indexed (never Processing) per the
    // requirement that completed documents must not revert to Processing.
    if (typeof chunkCount === "number" && chunkCount > 0) {
      return "Indexed";
    }
    return "Indexed";
  }
  return undefined;
}

// Terminal upload-queue statuses. Polling only needs to run while at least
// one job is still active (uploading, queued, processing, retrying, etc.).
const TERMINAL_QUEUE_STATUSES = new Set([
  "completed",
  "failed",
  "cancelled",
]);

function hasActiveJobs(entries: UploadQueueEntry[]): boolean {
  return entries.some(
    (entry) => !TERMINAL_QUEUE_STATUSES.has(entry.status),
  );
}

function folderToItem(
  folder: FolderDto,
  deleted = false,
  currentUserId?: string,
): Item {
  const ownerId = folder.owner_id ?? folder.created_by;
  return {
    id: folder.id,
    name: folder.name,
    kind: "folder",
    parent: folder.parent_folder_id ?? null,
    scope: currentUserId && ownerId !== currentUserId ? "shared" : "mine",
    owner: ownerId,
    modified: formatDate(folder.updated_at),
    modifiedAt: folder.updated_at,
    deleted: deleted
      ? { by: "ΓÇö", at: folder.deleted_at ? formatDate(folder.deleted_at) : "ΓÇö" }
      : undefined,
  };
}

function documentToItem(
  document: DocumentDto,
  deleted = false,
  currentUserId?: string,
): Item {
  const ownerId = document.owner_id ?? document.created_by;
  return {
    id: document.id,
    name: document.name,
    kind: "file",
    ext: extensionOf(document.name),
    size: formatSize(document.size),
    sizeBytes: document.size,
    parent: document.folder_id ?? null,
    scope: currentUserId && ownerId !== currentUserId ? "shared" : "mine",
    owner: ownerId,
    modified: formatDate(document.created_at),
    modifiedAt: document.created_at,
    status: mapProcessingStatus(
      document.processing_status,
      document.chunk_count,
    ),
    processingProgress: document.processing_progress,
    processingStage: document.processing_stage,
    processingMessage: document.processing_message,
    processingError: document.processing_error ?? undefined,
    chunk_count: document.chunk_count,
    deleted: deleted
      ? {
          by: "ΓÇö",
          at: document.deleted_at ? formatDate(document.deleted_at) : "ΓÇö",
        }
      : undefined,
  };
}

function sharedDocumentToItem(
  document: SharedDocumentDto,
  currentUserId: string | undefined,
  currentOrganizationId: string,
): Item {
  const item = documentToItem(
    { ...document, folder_id: null },
    false,
    currentUserId,
  );
  return {
    ...item,
    scope: "shared",
    parent: null,
    externalShare:
      document.sharing.original_organization_id !== currentOrganizationId,
    originalOrganizationId: document.sharing.original_organization_id,
    originalOrganizationName:
      document.sharing.original_organization_name ?? "Unknown organization",
    sharedBy:
      document.sharing.shared_by_name ||
      document.sharing.shared_by_email ||
      "Unknown sender",
    grantedPermission: document.sharing.permission,
    sharedAt: document.sharing.shared_at ?? undefined,
    accessStatus: document.sharing.access_status,
  };
}

function mergeSharedItems(items: Item[], sharedItems: Item[]): Item[] {
  const sharedById = new Map(sharedItems.map((item) => [item.id, item]));
  const merged = items.map((item) => {
    const sharedItem = sharedById.get(item.id);
    return sharedItem ? { ...item, ...sharedItem } : item;
  });
  const itemIds = new Set(merged.map((item) => item.id));
  return [
    ...merged,
    ...sharedItems.filter((item) => !itemIds.has(item.id)),
  ];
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

async function fetchSharedDocuments(
  token: string,
): Promise<SharedDocumentDto[]> {
  const documents = await apiRequest<SharedDocumentDto[]>("/documents/shared", {
    token,
  });
  return Array.isArray(documents) ? documents : [];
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
  refreshShared: () => Promise<void>;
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
  uploadQueue: UploadQueueEntry[];
  cancelUpload: (entry: UploadQueueEntry) => Promise<void>;
  retryUpload: (entry: UploadQueueEntry) => Promise<void>;
  dismissUpload: (clientId: string) => void;
  clearCompletedUploads: () => void;
  shareDocument: (documentId: string, recipientEmail: string, permission: string) => Promise<void>;
}

export interface UploadQueueResponseDto {
  items: Array<{
    document_id: string;
    job_id?: string | null;
    filename: string;
    folder_id?: string | null;
    status: string;
    stage?: string | null;
    progress?: number | null;
    error?: string | null;
    attempt?: number;
    max_attempts?: number;
    created_at?: string | null;
    updated_at?: string | null;
    completed_at?: string | null;
    cancelled_at?: string | null;
  }>;
}

const KMS = createContext<Ctx | null>(null);

export function KMSProvider({ children }: { children: ReactNode }) {
  const { token, user } = useAuth();
  const organizationId = user?.organization_id ?? null;

  const [items, setItems] = useState<Item[]>([]);
  const [inspected, inspect] = useState<Item | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploadQueue, setUploadQueue] = useState<UploadQueueEntry[]>([]);
  const requestId = useRef(0);
  const sharedRequestId = useRef(0);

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
    let sharedDocuments: SharedDocumentDto[] = [];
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

    try {
      sharedDocuments = await fetchSharedDocuments(token);
    } catch (err) {
      errors.push(toMessage(err, "Unable to load shared documents."));
    }

    if (currentRequest !== requestId.current) return;

    const mapped: Item[] = [
      ...folders.map((folder) => folderToItem(folder, false, user?.id)),
      ...documents.map((document) => documentToItem(document, false, user?.id)),
      ...deletedFolders.map((folder) => folderToItem(folder, true, user?.id)),
      ...deletedDocuments.map((document) => documentToItem(document, true, user?.id)),
    ];

    const sharedItems = sharedDocuments.map((document) =>
      sharedDocumentToItem(document, user?.id, organizationId),
    );
    setItems(mergeSharedItems(mapped, sharedItems));
    setLoading(false);
    setError(errors.length > 0 ? errors.join(" ") : null);
  }, [organizationId, token, user?.id]);

  const loadShared = useCallback(async () => {
    const currentRequest = ++sharedRequestId.current;
    if (!token || !organizationId) return;
    try {
      const documents = await fetchSharedDocuments(token);
      if (currentRequest !== sharedRequestId.current) return;
      const sharedItems = documents.map((document) =>
        sharedDocumentToItem(document, user?.id, organizationId),
      );
      const activeSharedIds = new Set(sharedItems.map((item) => item.id));
      setItems((current) => {
        const baseItems = current
          .filter((item) => {
            if (item.externalShare) return false;
            if (
              item.grantedPermission &&
              !activeSharedIds.has(item.id) &&
              user?.role !== "OWNER" &&
              user?.role !== "ADMIN" &&
              item.owner !== user?.id
            ) {
              return false;
            }
            return true;
          })
          .map((item) => ({
            ...item,
            externalShare: undefined,
            originalOrganizationId: undefined,
            originalOrganizationName: undefined,
            sharedBy: undefined,
            grantedPermission: undefined,
            sharedAt: undefined,
            accessStatus: undefined,
          }));
        return mergeSharedItems(baseItems, sharedItems);
      });
    } catch (err) {
      setError(toMessage(err, "Unable to refresh shared documents."));
    }
  }, [organizationId, token, user?.id, user?.role]);

  useEffect(() => {
    queueMicrotask(() => {
      void load();
    });
  }, [load]);

  // Refs used to own a single upload-queue polling loop.
  const pollingIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const inFlightRef = useRef(false);
  const cancelledRef = useRef(false);
  const uploadQueueRef = useRef<UploadQueueEntry[]>([]);
  // Abort controllers for in-flight local uploads, keyed by queue entry clientId.
  // Used to actually stop an upload when the user cancels it.
  const abortControllers = useRef<Map<string, AbortController>>(new Map());

  // Keep the ref in sync with render so event handlers see the latest queue.
  useEffect(() => {
    uploadQueueRef.current = uploadQueue;
  }, [uploadQueue]);

  const stopPolling = useCallback(() => {
    if (pollingIntervalRef.current !== null) {
      clearInterval(pollingIntervalRef.current);
      pollingIntervalRef.current = null;
    }
  }, []);

  const pollRef = useRef<(() => Promise<void>) | null>(null);

  const poll = useCallback(async () => {
    if (
      cancelledRef.current ||
      inFlightRef.current ||
      !token ||
      !organizationId
    ) {
      return;
    }

    inFlightRef.current = true;
    try {
      const data = await apiRequest<UploadQueueResponseDto>(
        '/documents/upload-queue?limit=50',
        { token },
      );
      if (cancelledRef.current) return;
      const TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled"]);
      const entries: UploadQueueEntry[] = data.items
        .filter((item) => !TERMINAL_STATUSES.has(item.status))
        .map((item) => ({
          clientId: `server:${item.document_id}`,
          documentId: item.document_id,
          jobId: item.job_id,
          filename: item.filename,
          folderId: item.folder_id ?? null,
          status: item.status,
          stage: item.stage,
          progress: item.progress,
          error: item.error,
          attempt: item.attempt,
          maxAttempts: item.max_attempts,
          createdAt: item.created_at ?? item.updated_at ?? "",
          updatedAt: item.updated_at ?? item.created_at ?? "",
          completedAt: item.completed_at,
          cancelledAt: item.cancelled_at,
          source: "server",
          dismissible: false,
        }));
      uploadQueueRef.current = entries;
      setUploadQueue(entries);
      if (hasActiveJobs(entries)) {
        // Keep the interval alive; it invokes the latest poll via the ref.
        if (pollingIntervalRef.current === null) {
          pollingIntervalRef.current = setInterval(
            () => void pollRef.current?.(),
            1000,
          );
        }
      } else {
        // All jobs reached a terminal state: stop polling.
        stopPolling();
      }
    } catch {
      // Ignore polling errors; the interval keeps retrying.
    } finally {
      inFlightRef.current = false;
    }
  }, [token, organizationId, stopPolling]);

  // Keep the ref in sync so the interval always invokes the latest poll.
  useEffect(() => {
    pollRef.current = poll;
  }, [poll]);

  // Start or resume polling while there are active (non-terminal) jobs.
  // Runs once on mount/token change and is also invoked explicitly after a
  // new upload or retry creates an active job.
  const startPollingIfActive = useCallback(() => {
    if (hasActiveJobs(uploadQueueRef.current)) {
      if (pollingIntervalRef.current === null) {
        void poll();
        pollingIntervalRef.current = setInterval(
          () => void pollRef.current?.(),
          1000,
        );
      }
    }
  }, [poll]);

  useEffect(() => {
    cancelledRef.current = false;
    queueMicrotask(() => {
      void poll();
    });
    return () => {
      cancelledRef.current = true;
      stopPolling();
    };
  }, [token, organizationId, poll, stopPolling]);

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

      const batchId = crypto.randomUUID();
      const newEntries: UploadQueueEntry[] = list.map((file) => ({
        clientId: `${batchId}:${file.name}:${crypto.randomUUID()}`,
        filename: file.name,
        folderId: parentId || null,
        status: "uploading",
        stage: null,
        progress: null,
        error: null,
        attempt: 0,
        maxAttempts: 0,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
        source: "local",
        dismissible: true,
      }));
      setUploadQueue(prev => [...prev, ...newEntries]);
      uploadQueueRef.current = [...(uploadQueueRef.current || []), ...newEntries];
      const failures: string[] = [];

      for (const [fileIndex, file] of list.entries()) {
        const entryId = newEntries[fileIndex].clientId;
        // Abort any earlier in-flight request for this entry, then start a
        // fresh abortable request so a user cancel actually stops the upload.
        const previousController = abortControllers.current.get(entryId);
        if (previousController) previousController.abort();
        const controller = new AbortController();
        abortControllers.current.set(entryId, controller);
        try {
          const form = new FormData();
          form.append("file", file);
          const document = await apiRequest<DocumentDto>("/documents/upload", {
            method: "POST",
            token,
            body: form,
            signal: controller.signal,
          });

          // Update queue entry to uploaded
          const uploadedAt = new Date().toISOString();
          const uploadedEntry = {
            ...newEntries[fileIndex],
            documentId: document.id,
            status: "uploaded",
            updatedAt: uploadedAt,
          };
          const matchesUpload = (entry: UploadQueueEntry) => entry.clientId === entryId;
          setUploadQueue(prev =>
            prev.some(matchesUpload)
              ? prev.map(e => matchesUpload(e) ? uploadedEntry : e)
              : [...prev, uploadedEntry]
          );
          uploadQueueRef.current = uploadQueueRef.current.some(matchesUpload)
            ? uploadQueueRef.current.map(e => matchesUpload(e) ? uploadedEntry : e)
            : [...uploadQueueRef.current, uploadedEntry];
          startPollingIfActive();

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
          // A user-initiated cancel aborts the request; don't relabel it as failed.
          const currentEntry = (uploadQueueRef.current ?? []).find(
            (e) => e.clientId === entryId,
          );
          if (currentEntry?.status === "cancelled") {
            failures.push(`Cancelled "${file.name}".`);
            continue;
          }
          // Duplicate upload (409): remove the entry from the queue instead
          // of marking it failed. The existing document remains unchanged.
          if (err instanceof ApiError && err.status === 409) {
            setUploadQueue(prev =>
              prev.filter(e => e.clientId !== entryId),
            );
            uploadQueueRef.current = uploadQueueRef.current.filter(
              e => e.clientId !== entryId,
            );
            failures.push(`"${file.name}" already exists in this folder.`);
            continue;
          }
          const errorMsg = toMessage(err, `Unable to upload "${file.name}".`);
          failures.push(errorMsg);
          // Update queue entry with error
          setUploadQueue(prev => prev.map(e =>
            e.clientId === entryId
              ? { ...e, status: "failed", error: errorMsg, updatedAt: new Date().toISOString() }
              : e
          ));
        } finally {
          abortControllers.current.delete(entryId);
        }
      }

      await load();
      if (failures.length > 0) setError(failures.join(" "));
      // Remove completed entries after a brief delay
      const clientIds = newEntries.map(e => e.clientId);
      const delay = newEntries.length * 300;
      setTimeout(() => {
        setUploadQueue(prev => prev.filter(e => !clientIds.includes(e.clientId)));
      }, delay);
    },
    [load, token, startPollingIfActive],
  );

  const cancelUpload = useCallback(
    async (entry: UploadQueueEntry) => {
      if (!token) return;
      const matchesEntry = (e: UploadQueueEntry) =>
        e.clientId === entry.clientId && e.filename === entry.filename;
      const setCancelled = () =>
        setUploadQueue(prev =>
          prev.map(e =>
            matchesEntry(e)
              ? { ...e, status: 'cancelled', updatedAt: new Date().toISOString() }
              : e
          )
        );

      // If a local upload is still in flight, abort the network request instead
      // of calling the backend: the clientId is not a server document ID, and
      // aborting is what actually stops the upload.
      const controller = abortControllers.current.get(entry.clientId);
      if (
        controller &&
        entry.source === 'local' &&
        !entry.documentId &&
        entry.status === 'uploading'
      ) {
        controller.abort();
        abortControllers.current.delete(entry.clientId);
        setCancelled();
        return;
      }

      // Server-side processing job: ask the backend to cancel it.
      if (entry.documentId) {
        try {
          await apiRequest<{ success: boolean }>(
            `/documents/${entry.documentId}/processing/cancel`,
            { method: "POST", token },
          );
        } catch {
          // Best effort: still mark the entry cancelled locally.
        }
        setCancelled();
        // Refresh to reflect server-side state.
        void poll();
        return;
      }

      // Local entry with nothing in flight: just mark it cancelled.
      setCancelled();
    },
    [token, poll],
  );

  const retryUpload = useCallback(
    async (entry: UploadQueueEntry) => {
      if (!token || !entry.documentId) return;
      try {
        await apiRequest<{ success: boolean }>(
          `/documents/${entry.documentId}/processing/retry`,
          { method: "POST", token },
        );
        setUploadQueue(prev => prev.map(e =>
          e.clientId === entry.clientId
            ? { ...e, status: 'retrying', error: null, updatedAt: new Date().toISOString() }
            : e
        ));
        uploadQueueRef.current = uploadQueueRef.current.map(e =>
          e.clientId === entry.clientId
            ? { ...e, status: 'retrying', error: null, updatedAt: new Date().toISOString() }
            : e,
        );
        // Retrying creates an active job: resume polling.
        startPollingIfActive();
        void poll();
      } catch {
        setUploadQueue(prev => prev.map(e =>
          e.clientId === entry.clientId
            ? { ...e, error: 'Failed to retry', updatedAt: new Date().toISOString() }
            : e
        ));
      }
    },
    [token, startPollingIfActive, poll],
  );

  const dismissUpload = useCallback(
    (clientId: string) => {
      setUploadQueue(prev => prev.filter(e => e.clientId !== clientId));
    },
    [],
  );

  const clearCompletedUploads = useCallback(() => {
    setUploadQueue(prev => prev.filter(e => e.status !== 'completed' && e.status !== 'cancelled'));
  }, []);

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

  const shareDocument = useCallback(
    async (documentId: string, recipientEmail: string, permission: string) => {
      if (!token) {
        setError("You must be signed in to share documents.");
        return;
      }
      if (!documentId) {
        setError("No document selected to share.");
        return;
      }
      if (!recipientEmail || !recipientEmail.trim()) {
        setError("Recipient email is required.");
        return;
      }
      try {
        await apiRequest(`/documents/${documentId}/permissions`, {
          method: "POST",
          token,
          body: JSON.stringify({
            recipient_email: recipientEmail.trim(),
            permission,
          }),
        });
        await load();
      } catch (err) {
        setError(toMessage(err, "Unable to share document."));
        throw err;
      }
    },
    [load, token],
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
    refreshShared: loadShared,
    createFolder,
    uploadFiles,
    rename,
    move,
    download,
    update,
    shareDocument,
    trash,
    restore,
    purge,
    add,
    uploadQueue,
    cancelUpload: cancelUpload,
    retryUpload: retryUpload,
    dismissUpload: dismissUpload,
    clearCompletedUploads: clearCompletedUploads,
  };

  return <KMS.Provider value={value}>{children}</KMS.Provider>;
}

export function useKMS() {
  const context = useContext(KMS);
  if (!context) throw new Error("useKMS must be used inside KMSProvider");
  return context;
}

export const UploadQueuePanel = () => {
  const { uploadQueue, cancelUpload, retryUpload, dismissUpload, clearCompletedUploads } = useKMS();

  const hasActive = uploadQueue.some(e => e.status !== 'uploaded' && e.status !== 'completed' && e.status !== 'cancelled');

  const activeEntries = uploadQueue.filter(e =>
    e.status !== 'uploaded' && e.status !== 'completed' && e.status !== 'cancelled'
  );

  const completedEntries = uploadQueue.filter(e =>
    e.status === 'completed' || e.status === 'cancelled'
  );

  return (
    <div className="fixed right-0 top-0 bottom-0 w-80 bg-white shadow-2xl border-l border-border max-h-screen overflow-y-auto z-50 opacity-0 transition-opacity duration-300 ease-in-out [&.open]:opacity-100 [&.closed]:opacity-0 [&.minimized]:translate-x-full [&.minimized]:z-10" style={{ right: 0 }}>
      <div className="flex items-center gap-2 px-4 py-3 border-b border-border">
        <h3 className="font-medium text-sm">Upload Queue</h3>
        <button
          onClick={() => dismissUpload('toggle')}
          className="icon-button rounded-md p-1 text-slate-400 hover:bg-slate-100"
          aria-label="Minimize"
        >
          <Icon name="panel" />
        </button>
      </div>

      {hasActive ? (
        <>
          {activeEntries.length > 0 && (
            <div className="px-4 py-2 overflow-y-auto max-h-[400px]" style={{ maxHeight: '400px' }}>
              {activeEntries.map((entry) => {
                const statusMap: Record<string, string> = {
                  uploading: 'Uploading',
                  uploaded: 'Queued',
                  queued: 'Queued',
                  processing: 'Processing',
                  extracting: 'Extracting',
                  chunking: 'Chunking',
                  embedding: 'Embedding',
                  indexing: 'Indexing',
                  retrying: 'Retrying',
                  cancelled: 'Cancelled',
                  failed: 'Failed',
                };
                const statusLabel = statusMap[entry.status] || entry.status;
                const stageLabel = entry.stage ? ` · ${entry.stage}` : '';
                const progressText = entry.progress !== null && entry.progress !== undefined
                  ? `${entry.progress}%` : '';

                return (
                  <div
key={entry.clientId ?? entry.documentId ?? entry.filename}
                    className="flex items-center gap-3 px-3 py-2 rounded-md hover:bg-slate-50 transition-colors"
                    style={{ background: entry.status === 'failed' ? 'rgba(239, 68, 68, 0.1)' : entry.status === 'cancelled' ? 'rgba(107, 114, 124, 0.1)' : 'transparent' }}
                  >
                    <div className="w-2 h-2 rounded-full" style={{ background: entry.status === 'failed' ? '#ef4444' : entry.status === 'cancelled' ? '#6b727c' : '#3b82f6' }} />
                    <div className="flex-1 min-w-0">
                      <p className="text-xs font-medium break-all">{entry.filename}</p>
                      <p className="text-[10px] text-slate-500">{statusLabel}${stageLabel} ${progressText}</p>
                    </div>
                    <div className="flex gap-1">
                      {entry.status !== 'failed' && entry.status !== 'cancelled' && entry.status !== 'completed' && (
                        <button
                          onClick={() => cancelUpload(entry)}
                          className="icon-button rounded-md p-0.5 text-xs text-red-600 hover:bg-red-100"
                          aria-label="Cancel"
                        >
                          <Icon name="x" />
                        </button>
                      )}
                      {(entry.status === 'uploading' || entry.status === 'queued' || entry.status === 'processing' || entry.status === 'extracting' || entry.status === 'chunking' || entry.status === 'embedding' || entry.status === 'indexing') && (
                        <button
                          onClick={() => retryUpload(entry)}
                          className="icon-button rounded-md p-0.5 text-xs text-orange-600 hover:bg-orange-100"
                          aria-label="Retry"
                        >
                          <Icon name="plus" />
                        </button>
                      )}
                      {entry.dismissible && (
                        <button
                          onClick={() => dismissUpload(entry.clientId)}
                          className="icon-button rounded-md p-0.5 text-xs text-slate-400 hover:bg-slate-100"
                          aria-label="Dismiss"
                        >
                          <Icon name="x" />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {completedEntries.length > 0 && (
            <div className="px-4 py-2 text-[10px] text-slate-500">
              {completedEntries.length} completed{completedEntries.length > 1 && 's'}
            </div>
          )}
        </>
      ) : null}

      {uploadQueue.length === 0 && (
        <button
          onClick={() => clearCompletedUploads()}
          className="fixed bottom-4 right-4 rounded-full bg-primary/10 px-3 py-2 text-sm text-primary hover:bg-primary/20 transition-colors"
          aria-label="Clear completed"
        >
          Clear completed
        </button>
      )}
    </div>
  );
};
