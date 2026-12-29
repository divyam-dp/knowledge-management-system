"use client";

import { useState } from "react";
import { Btn, input } from "@/components/ui";
import { useKMS } from "@/lib/store";
import { ApiError } from "@/lib/api";

type PermissionOption = "admin" | "member" | "viewer";

interface ShareDialogProps {
  open: boolean;
  onClose: () => void;
  documentId: string;
  documentName: string;
  userRole: string | null;
}

const PERMISSION_OPTIONS: PermissionOption[] = ["admin", "member", "viewer"];

const permissionLabel = (p: PermissionOption) =>
  p.charAt(0).toUpperCase() + p.slice(1);

const allowedPermissionsForRole = (role: string | null): PermissionOption[] => {
  switch (role) {
    case "OWNER":
    case "ADMIN":
      return PERMISSION_OPTIONS;
    case "MEMBER":
      return ["member", "viewer"];
    default:
      return [];
  }
};

export default function ShareDialog({
  open,
  onClose,
  documentId,
  documentName,
  userRole,
}: ShareDialogProps) {
  const { shareDocument } = useKMS();
  const [email, setEmail] = useState("");
  const allowed = allowedPermissionsForRole(userRole);
  const [permission, setPermission] = useState<PermissionOption>(
    () => allowed[0] ?? "viewer",
  );
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const options = allowed;

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError("");
    if (!email.trim()) {
      setError("Recipient email is required.");
      return;
    }
    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRegex.test(email.trim())) {
      setError("Please enter a valid email address.");
      return;
    }
    if (options.length === 0) {
      setError("You do not have permission to share documents.");
      return;
    }
    setSubmitting(true);
    try {
      await shareDocument(documentId, email.trim(), permission);
      setEmail("");
      setPermission("viewer");
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message || "Unable to share document.");
      } else if (err instanceof Error) {
        setError(err.message || "Unable to share document.");
      } else {
        setError("Unable to share document. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center"
      role="dialog"
      aria-modal="true"
      aria-label="Share document"
    >
      <div
        className="fixed inset-0 bg-black/40 backdrop-blur-sm"
        onClick={onClose}
      />
      <div className="relative w-full max-w-md mx-auto p-6">
        <div className="bg-white rounded-2xl shadow-lg ring-1 ring-black/10 p-6">
          <h2 className="text-lg font-semibold text-slate-900 mb-1">
            Share document
          </h2>
          <p className="text-sm text-slate-500 mb-4">
            Document: <span className="font-medium">{documentName}</span>
          </p>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">
                Recipient email
              </label>
              <input
                id="share-recipient-email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="recipient@example.com"
                className={input}
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">
                Permission
              </label>
              <div className="grid gap-2">
                {options.map((p) => (
                  <label
                    key={p}
                    className={`flex items-center gap-2 rounded-lg border px-3 py-2 cursor-pointer text-sm ${
                      permission === p
                        ? "bg-blue-50 border-blue-200 text-blue-700"
                        : "bg-white border-slate-200 text-slate-700 hover:border-slate-300"
                    }`}
                  >
                    <input
                      type="radio"
                      name="share-permission"
                      value={p}
                      checked={permission === p}
                      onChange={() => setPermission(p)}
                      className="h-4 w-4 text-blue-600"
                    />
                    {permissionLabel(p)}
                  </label>
                ))}
              </div>
            </div>

            {error && (
              <p className="text-sm text-red-600">{error}</p>
            )}

            <div className="flex justify-end gap-2 mt-6">
              <Btn
                onClick={onClose}
                disabled={submitting}
                className="text-slate-700"
              >
                Cancel
              </Btn>
              <Btn
                primary
                type="submit"
                disabled={submitting || options.length === 0 || !email.trim()}
              >
                {submitting ? "Sharing…" : "Share"}
              </Btn>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
