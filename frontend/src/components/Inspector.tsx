"use client";
import { useState } from "react";
import { useAuth } from "@/lib/auth";
import { useKMS } from "@/lib/store";
import { apiRequest } from "@/lib/api";
import { input } from "@/components/ui";
import { Btn, glyph, Icon, StatusBadge } from "./ui";

export default function Inspector() {
  const { inspected: i, inspect, trash, download, refresh } = useKMS();
  const { user, token } = useAuth();
  const role = user?.role ?? "MEMBER";
  const [shareOpen, setShareOpen] = useState(false);
  const [recipientEmail, setRecipientEmail] = useState("");
  const [permission, setPermission] = useState<"admin" | "member" | "viewer">("viewer");
  const [sharing, setSharing] = useState(false);
  const [shareError, setShareError] = useState("");
  const [shareNotice, setShareNotice] = useState("");
  const canShare =
    (role === "OWNER" || role === "ADMIN") &&
    i?.kind === "file" &&
    !i.externalShare;

  const submitShare = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || !i || !canShare || !recipientEmail.trim()) return;
    setSharing(true);
    setShareError("");
    setShareNotice("");
    try {
      await apiRequest(`/documents/${i.id}/permissions`, {
        method: "POST",
        token,
        body: JSON.stringify({
          recipient_email: recipientEmail.trim(),
          permission,
        }),
      });
      setShareNotice("Document shared successfully.");
      setRecipientEmail("");
      await refresh();
    } catch (error) {
      setShareError(
        error instanceof Error ? error.message : "Unable to share this document.",
      );
    } finally {
      setSharing(false);
    }
  };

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
                {i.grantedPermission && (
                  <>
                    <dt className="text-slate-500">Original org</dt><dd>{i.originalOrganizationName}</dd>
                    <dt className="text-slate-500">Shared by</dt><dd>{i.sharedBy}</dd>
                    <dt className="text-slate-500">Permission</dt><dd className="capitalize">{i.grantedPermission}</dd>
                    <dt className="text-slate-500">Shared</dt><dd>{i.sharedAt ? new Date(i.sharedAt).toLocaleDateString() : "—"}</dd>
                    <dt className="text-slate-500">Access</dt><dd className="capitalize">{i.accessStatus}</dd>
                  </>
                )}
              </dl>
            </div>
            <footer className="flex gap-2 border-t border-slate-100 p-4">
              {i.kind === "file" && <Btn primary icon="download" onClick={() => void download(i)}>Download</Btn>}
              {canShare && (
                <Btn icon="share" onClick={() => {
                  setShareError("");
                  setShareNotice("");
                  setShareOpen(true);
                }}>
                  Share
                </Btn>
              )}
              <Btn danger icon="trash" disabled={(role !== "OWNER" && role !== "ADMIN") || i.externalShare} onClick={() => trash([i.id])}>Delete</Btn>
            </footer>
          </>
        )}
      </aside>
      {shareOpen && i && canShare && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-slate-900/30 p-4">
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="share-document-title"
            className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id="share-document-title" className="text-lg font-semibold">Share document</h2>
                <p className="mt-1 truncate text-sm text-slate-500">{i.name}</p>
              </div>
              <button
                type="button"
                onClick={() => setShareOpen(false)}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
                aria-label="Close share dialog"
              >
                <Icon name="x" />
              </button>
            </div>
            <form onSubmit={submitShare} className="mt-5 space-y-4">
              <label className="block space-y-1.5 text-sm">
                <span className="font-medium">Recipient email</span>
                <input
                  type="email"
                  required
                  className={input}
                  value={recipientEmail}
                  onChange={(event) => setRecipientEmail(event.target.value)}
                  placeholder="name@example.com"
                  autoComplete="email"
                />
              </label>
              <label className="block space-y-1.5 text-sm">
                <span className="font-medium">Document permission</span>
                <select
                  className={input}
                  value={permission}
                  onChange={(event) => setPermission(event.target.value as typeof permission)}
                >
                  <option value="viewer">Viewer · read-only</option>
                  <option value="member">Member · read, write and edit</option>
                  <option value="admin">Admin · full document access</option>
                </select>
              </label>
              {shareError && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">{shareError}</p>}
              {shareNotice && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700" role="status">{shareNotice}</p>}
              <div className="flex justify-end gap-2">
                <Btn onClick={() => setShareOpen(false)}>Cancel</Btn>
                <Btn primary type="submit" disabled={sharing || !recipientEmail.trim()}>
                  {sharing ? "Sharing..." : "Share"}
                </Btn>
              </div>
            </form>
          </section>
        </div>
      )}
    </>
  );
}
