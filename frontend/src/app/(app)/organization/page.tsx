"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Btn, input, PageHeader, RoleBadge, td, th } from "@/components/ui";
import { PERMISSIONS } from "@/lib/data";
import { ApiError, apiRequest } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useKMS } from "@/lib/store";
import type { JoinRequest, OrganizationSummary, Role } from "@/lib/types";

const ROLES: Role[] = ["OWNER", "ADMIN", "MEMBER", "VIEWER"];

function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "—"
    : date.toLocaleDateString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
      });
}

export default function Organization() {
  const router = useRouter();
  const { items } = useKMS();
  const { user, token, logout } = useAuth();
  const [name, setName] = useState("");
  const [search, setSearch] = useState("");
  const [organizations, setOrganizations] = useState<OrganizationSummary[]>([]);
  const [requests, setRequests] = useState<JoinRequest[]>([]);
  const [loading, setLoading] = useState(false);
  const [submittingId, setSubmittingId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const role = user?.role ?? "MEMBER";
  const organizationId = user?.organization_id;

  const loadRequests = useCallback(async () => {
    if (!token || organizationId) return;
    try {
      const data = await apiRequest<JoinRequest[]>("/organizations/me/join-requests", {
        token,
      });
      setRequests(Array.isArray(data) ? data : []);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        logout();
        router.replace("/sign-in");
        return;
      }
      setError(err instanceof Error ? err.message : "Unable to load your join requests.");
    }
  }, [logout, organizationId, router, token]);

  useEffect(() => {
    if (!token || !organizationId) return;
    let cancelled = false;
    apiRequest<{ id: string; name: string }>(`/organizations/${organizationId}`, { token })
      .then((organization) => {
        if (!cancelled) setName(organization.name);
      })
      .catch(() => {
        if (!cancelled) setName("");
      });
    return () => {
      cancelled = true;
    };
  }, [token, organizationId]);

  useEffect(() => {
    queueMicrotask(() => {
      void loadRequests();
    });
  }, [loadRequests]);

  const searchOrganizations = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || !search.trim()) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest<OrganizationSummary[]>(
        `/organizations/?search=${encodeURIComponent(search.trim())}`,
        { token },
      );
      setOrganizations(Array.isArray(result) ? result : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to search organizations.");
    } finally {
      setLoading(false);
    }
  };

  const submitRequest = async (organization: OrganizationSummary) => {
    if (!token) return;
    setSubmittingId(organization.id);
    setError("");
    setNotice("");
    try {
      const request = await apiRequest<JoinRequest>(
        `/organizations/${organization.id}/join-requests/`,
        {
        method: "POST",
        token,
        body: JSON.stringify({}),
        },
      );
      if (request?.id) {
        setRequests((previous) => [
          request,
          ...previous.filter((item) => item.id !== request.id),
        ]);
      }
      setNotice(`Join request sent to ${organization.name}.`);
      await loadRequests();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to submit the join request.");
    } finally {
      setSubmittingId(null);
    }
  };

  const pendingOrganizationIds = new Set(
    requests.filter((request) => request.status === "pending").map((request) => request.organization_id),
  );
  const statusTone = (status: JoinRequest["status"]) =>
    status === "approved"
      ? "bg-emerald-50 text-emerald-700"
      : status === "rejected"
        ? "bg-red-50 text-red-700"
        : "bg-amber-50 text-amber-700";

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader title="Organization" />
      {error && (
        <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700" role="status">
          {notice}
        </p>
      )}

      {organizationId ? (
        <>
          <section className="rounded-2xl border border-black/5 bg-white p-4 text-sm shadow-sm">
            <div className="text-lg font-semibold">{name || "Organization"}</div>
            <div className="mt-1 flex items-center gap-2 text-slate-500">
              Your role <RoleBadge role={role} /> ·{" "}
              {items.filter((item) => item.kind === "file" && !item.deleted).length} documents
            </div>
          </section>
          <section>
            <h2 className="mb-2 text-sm font-medium text-slate-500">Permission matrix</h2>
            <table className="w-full rounded-2xl border border-black/5 bg-white shadow-sm">
              <thead className="border-b border-slate-200 bg-slate-50">
                <tr>
                  <th className={th}>Permission</th>
                  {ROLES.map((candidate) => (
                    <th key={candidate} className={`${th} text-center`}>{candidate}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {PERMISSIONS.map(([permission, values]) => (
                  <tr key={permission} className="border-b border-slate-100">
                    <td className={td}>{permission}</td>
                    {values.map((allowed, index) => (
                      <td key={index} className={`${td} text-center ${allowed ? "text-blue-600" : "text-slate-300"}`}>
                        {allowed ? "✓" : "—"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      ) : (
        <>
          <section className="rounded-2xl border border-black/5 bg-white p-5 shadow-sm">
            <h2 className="text-base font-semibold">Find an organization</h2>
            <p className="mt-1 text-sm text-slate-500">
              Search for an organization and request to join. Membership is granted only after its Owner or Admin approves.
            </p>
            <form onSubmit={searchOrganizations} className="mt-4 flex flex-wrap gap-2">
              <input
                className={`${input} min-w-[220px] flex-1`}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Organization name"
                aria-label="Search organizations"
                minLength={1}
              />
              <Btn primary type="submit" disabled={loading || !search.trim()}>
                {loading ? "Searching..." : "Search"}
              </Btn>
            </form>
            {organizations.length > 0 && (
              <ul className="mt-4 divide-y divide-slate-100 rounded-xl border border-slate-100">
                {organizations.map((organization) => {
                  const pending = pendingOrganizationIds.has(organization.id);
                  return (
                    <li key={organization.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                      <span className="text-sm font-medium">{organization.name}</span>
                      <Btn
                        disabled={pending || submittingId === organization.id}
                        onClick={() => void submitRequest(organization)}
                      >
                        {pending ? "Request pending" : submittingId === organization.id ? "Sending..." : "Request to join"}
                      </Btn>
                    </li>
                  );
                })}
              </ul>
            )}
            {!loading && search.trim() && organizations.length === 0 && (
              <p className="mt-4 text-sm text-slate-500">No matching organizations found.</p>
            )}
          </section>

          <section className="rounded-2xl border border-black/5 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold">Your join requests</h2>
                <p className="mt-1 text-sm text-slate-500">Approved membership takes effect after you sign in again.</p>
              </div>
              <Btn onClick={() => void loadRequests()}>Refresh</Btn>
            </div>
            {requests.length === 0 ? (
              <p className="mt-4 text-sm text-slate-500">You have not submitted any join requests.</p>
            ) : (
              <ul className="mt-4 divide-y divide-slate-100">
                {requests.map((request) => (
                  <li key={request.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                    <div>
                      <p className="text-sm font-medium">{request.organization_name ?? request.organization_id}</p>
                      <p className="text-xs text-slate-400">Requested {formatDate(request.created_at)}</p>
                    </div>
                    <span className={`rounded-full px-2.5 py-1 text-xs font-medium capitalize ${statusTone(request.status)}`}>
                      {request.status}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {requests.some((request) => request.status === "approved") && (
              <Btn
                primary
                className="mt-3"
                onClick={() => {
                  logout();
                  router.replace("/sign-in");
                }}
              >
                Sign in to access your organization
              </Btn>
            )}
          </section>
        </>
      )}
    </div>
  );
}
