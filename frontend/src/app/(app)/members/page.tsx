"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { Btn, input, PageHeader, RoleBadge, td, th } from "@/components/ui";
import { apiRequest, ApiError } from "@/lib/api";
import { normalizeRole, useAuth } from "@/lib/auth";
import type {
  JoinRequest,
  Membership,
  OrganizationUserDto,
  Role,
  SharingActivityDto,
} from "@/lib/types";

function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function statusTone(status: Membership["status"]): string {
  if (status === "active") return "bg-emerald-50 text-emerald-700";
  if (status === "inactive") return "bg-amber-50 text-amber-700";
  return "bg-red-50 text-red-700";
}

export default function Members() {
  const router = useRouter();
  const { user, token, logout } = useAuth();
  const [filter, setFilter] = useState<"" | Role>("");
  const [members, setMembers] = useState<Membership[]>([]);
  const [profiles, setProfiles] = useState<Record<string, OrganizationUserDto>>({});
  const [requests, setRequests] = useState<JoinRequest[]>([]);
  const [sharingActivity, setSharingActivity] = useState<SharingActivityDto[]>([]);
  const [loadingMembers, setLoadingMembers] = useState(false);
  const [loadingRequests, setLoadingRequests] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [processingId, setProcessingId] = useState<string | null>(null);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [changingRoleId, setChangingRoleId] = useState<string | null>(null);
  const [revokingShareId, setRevokingShareId] = useState<string | null>(null);

  const role = user?.role ?? null;
  const organizationId = user?.organization_id ?? null;
  const admin = role === "OWNER" || role === "ADMIN";

  const handleError = useCallback(
    (err: unknown, fallback: string) => {
      if (err instanceof ApiError) {
        if (err.status === 401) {
          logout();
          router.replace("/sign-in");
          return;
        }
        setError(err.message);
        return;
      }
      setError(fallback);
    },
    [logout, router],
  );

  const loadMembers = useCallback(async () => {
    if (!token || !organizationId) return;
    setLoadingMembers(true);
    setError("");
    try {
      const data = await apiRequest<Membership[]>(
        `/organizations/${organizationId}/members/`,
        { token },
      );
      setMembers(
        (Array.isArray(data) ? data : []).map((member) => ({
          ...member,
          role: normalizeRole(member.role) ?? "MEMBER",
        })),
      );

      try {
        const directory = await apiRequest<OrganizationUserDto[]>("/users/", { token });
        setProfiles(
          Object.fromEntries(
            (Array.isArray(directory) ? directory : []).map((entry) => [entry.id, entry]),
          ),
        );
      } catch (err) {
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          handleError(err, "Unable to load member profiles.");
        }
      }
    } catch (err) {
      handleError(err, "Unable to load organization members.");
    } finally {
      setLoadingMembers(false);
    }
  }, [handleError, organizationId, token]);

  const loadRequests = useCallback(async () => {
    if (!token || !organizationId) {
      setRequests([]);
      return;
    }
    setLoadingRequests(true);
    try {
      const data = await apiRequest<JoinRequest[]>(
        `/organizations/${organizationId}/join-requests/${admin ? "?status=pending" : ""}`,
        { token },
      );
      setRequests(Array.isArray(data) ? data : []);
    } catch (err) {
      handleError(err, "Unable to load pending join requests.");
    } finally {
      setLoadingRequests(false);
    }
  }, [admin, handleError, organizationId, token]);

  const loadSharingActivity = useCallback(async () => {
    if (!token || !admin) {
      setSharingActivity([]);
      return;
    }
    try {
      const data = await apiRequest<SharingActivityDto[]>("/documents/sharing-activity", {
        token,
      });
      setSharingActivity(Array.isArray(data) ? data : []);
    } catch (err) {
      handleError(err, "Unable to load document-sharing activity.");
    }
  }, [admin, handleError, token]);

  useEffect(() => {
    queueMicrotask(() => {
      void loadMembers();
    });
  }, [loadMembers]);

  useEffect(() => {
    queueMicrotask(() => {
      void loadRequests();
    });
  }, [loadRequests]);

  useEffect(() => {
    queueMicrotask(() => {
      void loadSharingActivity();
    });
  }, [loadSharingActivity]);

  const rows = useMemo(
    () => members.filter((member) => !filter || member.role === filter),
    [filter, members],
  );

  const reviewRequest = async (request: JoinRequest, status: "approved" | "rejected") => {
    if (!token || !organizationId) return;
    setProcessingId(request.id);
    setError("");
    setNotice("");
    try {
      await apiRequest(`/organizations/${organizationId}/join-requests/${request.id}`, {
        method: "PATCH",
        token,
        body: JSON.stringify({ status }),
      });
      setRequests((previous) => previous.filter((item) => item.id !== request.id));
      setNotice(
        status === "approved"
          ? "Join request approved. The user must sign in again to receive a normal access token."
          : "Join request rejected.",
      );
      if (status === "approved") {
        void loadMembers();
      }
    } catch (err) {
      handleError(err, "Unable to process the join request.");
    } finally {
      setProcessingId(null);
    }
  };

  const revokeMember = async (member: Membership) => {
    if (!token || !organizationId) return;
    if (typeof window !== "undefined" && !window.confirm("Revoke this member's access?")) {
      return;
    }
    setRevokingId(member.user_id);
    setError("");
    setNotice("");
    try {
      await apiRequest(`/organizations/${organizationId}/members/${member.user_id}`, {
        method: "DELETE",
        token,
      });
      setMembers((previous) => previous.filter((item) => item.user_id !== member.user_id));
      setNotice(
        "Membership revoked. The user must be approved again before regaining access.",
      );
    } catch (err) {
      handleError(err, "Unable to revoke this member.");
    } finally {
      setRevokingId(null);
    }
  };

  const changeRole = async (member: Membership, nextRole: Role) => {
    if (!token || !organizationId || member.role === nextRole) return;
    setChangingRoleId(member.user_id);
    setError("");
    setNotice("");
    try {
      const updated = await apiRequest<{ role?: string }>(
        `/organizations/${organizationId}/members/${member.user_id}/role`,
        {
          method: "PATCH",
          token,
          body: JSON.stringify({ role: nextRole.toLowerCase() }),
        },
      );
      const normalized = normalizeRole(updated?.role) ?? nextRole;
      setMembers((previous) =>
        previous.map((item) =>
          item.user_id === member.user_id ? { ...item, role: normalized } : item,
        ),
      );
      setNotice(`Role updated to ${normalized}.`);
    } catch (err) {
      handleError(err, "Unable to change this member's role.");
    } finally {
      setChangingRoleId(null);
    }
  };

  const revokeShare = async (activity: SharingActivityDto) => {
    if (!token || !activity.can_revoke) return;
    const key = `${activity.document_id}:${activity.recipient_user_id}`;
    if (typeof window !== "undefined" && !window.confirm("Revoke this document's access for the recipient?")) {
      return;
    }
    setRevokingShareId(key);
    setError("");
    setNotice("");
    try {
      await apiRequest(
        `/documents/${activity.document_id}/permissions/${activity.recipient_user_id}`,
        { method: "DELETE", token },
      );
      setSharingActivity((previous) =>
        previous.map((item) =>
          item.document_id === activity.document_id &&
          item.recipient_user_id === activity.recipient_user_id
            ? { ...item, status: "revoked", can_revoke: false }
            : item,
        ),
      );
      setNotice("Document access revoked.");
    } catch (err) {
      handleError(err, "Unable to revoke document access.");
    } finally {
      setRevokingShareId(null);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader title="Members">
        <select value={filter} onChange={(e) => setFilter(e.target.value as "" | Role)} className={input} aria-label="Role filter">
          <option value="">All roles</option><option>OWNER</option><option>ADMIN</option><option>MEMBER</option><option>VIEWER</option>
        </select>
        <Btn primary disabled title="Invite endpoint is not available yet">Invite member</Btn>
      </PageHeader>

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

      <table className="w-full rounded-2xl border border-black/5 shadow-sm bg-white">
        <thead className="border-b border-slate-200 bg-slate-50">
          <tr>
            <th className={th}>Name / User ID</th>
            <th className={th}>Email</th>
            <th className={th}>Role</th>
            <th className={th}>Status</th>
            <th className={th}>Joined</th>
            <th className={th}>Actions</th>
          </tr>
        </thead>
        <tbody>
          {loadingMembers && (
            <tr><td className={`${td} text-slate-500`} colSpan={6}>Loading members...</td></tr>
          )}
          {!loadingMembers && rows.length === 0 && (
            <tr><td className={`${td} text-slate-500`} colSpan={6}>No members found.</td></tr>
          )}
          {!loadingMembers && rows.map((member) => {
            const profile = profiles[member.user_id];
            const isSelf = member.user_id === user?.id;
            const owner = member.role === "OWNER";
            const peerAdmin = role === "ADMIN" && member.role === "ADMIN";
            const locked = !admin || owner || peerAdmin || isSelf;
            return (
              <tr key={member.id} className="border-b border-slate-100">
                <td className={td}>
                  <span className="block text-sm">{profile?.full_name ?? member.user_id}</span>
                  <span className="text-[11px] text-slate-400">{member.user_id}</span>
                </td>
                <td className={`${td} text-slate-500`}>{profile?.email ?? "—"}</td>
                <td className={td}><RoleBadge role={member.role} /></td>
                <td className={td}>
                  <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium capitalize ${statusTone(member.status)}`}>
                    {member.status}
                  </span>
                </td>
                <td className={`${td} text-slate-500`}>{formatDate(member.joined_at ?? member.created_at)}</td>
                <td className={td}>
                  {locked ? (
                    <span className="text-xs text-slate-400">—</span>
                  ) : (
                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        aria-label={`Change role for ${profile?.full_name ?? member.user_id}`}
                        value={member.role}
                        disabled={changingRoleId === member.user_id}
                        onChange={(e) => void changeRole(member, e.target.value as Role)}
                        className={input}
                      >
                        {(["ADMIN", "MEMBER", "VIEWER"] as Role[]).map((candidate) => (
                          <option key={candidate} value={candidate}>{candidate}</option>
                        ))}
                      </select>
                      <button
                        className="text-red-600 disabled:opacity-50"
                        disabled={revokingId === member.user_id}
                        onClick={() => revokeMember(member)}
                      >
                        {revokingId === member.user_id ? "Revoking..." : "Revoke"}
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      <section className="rounded-2xl border border-black/5 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold">
                {admin ? "Pending join requests" : "Join requests"}
              </h2>
              <p className="mt-1 text-sm text-slate-500">
                {admin
                  ? "OWNER or ADMIN approval is required before onboarding users can join."
                  : "Read-only status of requests submitted to this organization."}
              </p>
            </div>
            <Btn onClick={() => void loadRequests()} disabled={loadingRequests}>
              {loadingRequests ? "Refreshing..." : "Refresh"}
            </Btn>
          </div>

          {loadingRequests ? (
            <p className="mt-4 text-sm text-slate-500">Loading pending requests...</p>
          ) : requests.length === 0 ? (
            <p className="mt-4 rounded-xl bg-slate-50 px-3 py-3 text-sm text-slate-500">
              {admin ? "No pending join requests." : "No join requests."}
            </p>
          ) : (
            <ul className="mt-4 space-y-2">
              {requests.map((request) => (
                <li key={request.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-100 px-4 py-3">
                  <div>
                    <p className="text-sm font-medium">
                      {request.user_full_name || request.user_email || request.user_id}
                    </p>
                    <p className="text-xs text-slate-500">
                      {request.user_email || request.user_id}
                      {request.status !== "pending" && ` · ${request.status}`}
                    </p>
                    {request.message && <p className="text-xs text-slate-500">{request.message}</p>}
                    <p className="text-xs text-slate-400">Requested {formatDate(request.created_at)}</p>
                  </div>
                  {admin && request.status === "pending" ? (
                    <div className="flex gap-2">
                      <Btn
                        primary
                        disabled={processingId === request.id}
                        onClick={() => void reviewRequest(request, "approved")}
                      >
                        {processingId === request.id ? "Saving..." : "Approve"}
                      </Btn>
                      <Btn
                        danger
                        disabled={processingId === request.id}
                        onClick={() => void reviewRequest(request, "rejected")}
                      >
                        Reject
                      </Btn>
                    </div>
                  ) : (
                    <span className={`rounded-full px-2.5 py-1 text-xs font-medium capitalize ${request.status === "approved" ? "bg-emerald-50 text-emerald-700" : request.status === "rejected" ? "bg-red-50 text-red-700" : "bg-amber-50 text-amber-700"}`}>
                      {request.status}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
      </section>

      {admin && (
        <section className="rounded-2xl border border-black/5 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold">Document sharing activity</h2>
              <p className="mt-1 text-sm text-slate-500">
                Shares sent by this organization and external documents shared with its members.
              </p>
            </div>
            <Btn onClick={() => void loadSharingActivity()}>Refresh</Btn>
          </div>
          {sharingActivity.length === 0 ? (
            <p className="mt-4 text-sm text-slate-500">No document-sharing activity.</p>
          ) : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[980px] text-left">
                <thead className="border-b border-slate-200 bg-slate-50">
                  <tr>
                    <th className={th}>Document / original organization</th>
                    <th className={th}>Sender</th>
                    <th className={th}>Recipient / organization</th>
                    <th className={th}>Permission</th>
                    <th className={th}>Shared</th>
                    <th className={th}>Status / action</th>
                  </tr>
                </thead>
                <tbody>
                  {sharingActivity.map((activity) => {
                    const key = `${activity.document_id}:${activity.recipient_user_id}`;
                    return (
                      <tr key={key} className="border-b border-slate-100">
                        <td className={td}>
                          <span className="block font-medium">{activity.document_name}</span>
                          <span className="text-xs text-slate-500">
                            {activity.original_organization_name ?? activity.original_organization_id}
                          </span>
                          <span className="block text-xs text-slate-500">
                            Owner: {activity.document_owner_name ?? activity.document_owner_email ?? activity.document_owner_id ?? "Unknown"}
                          </span>
                        </td>
                        <td className={td}>
                          {activity.shared_by_name ?? activity.shared_by_email ?? activity.shared_by_user_id}
                        </td>
                        <td className={td}>
                          <span className="block">{activity.recipient_name ?? activity.recipient_email ?? activity.recipient_user_id}</span>
                          <span className="text-xs text-slate-500">
                            {activity.recipient_organization_name ?? activity.recipient_organization_id}
                          </span>
                        </td>
                        <td className={`${td} capitalize`}>{activity.permission}</td>
                        <td className={td}>{formatDate(activity.shared_at)}</td>
                        <td className={td}>
                          <span className={`mr-2 rounded-full px-2 py-0.5 text-xs capitalize ${activity.status === "active" ? "bg-emerald-50 text-emerald-700" : activity.status === "revoked" ? "bg-slate-100 text-slate-600" : "bg-amber-50 text-amber-700"}`}>
                            {activity.status}
                          </span>
                          {activity.can_revoke && (
                            <button
                              className="text-xs font-medium text-red-600 disabled:opacity-50"
                              disabled={revokingShareId === key}
                              onClick={() => void revokeShare(activity)}
                            >
                              {revokingShareId === key ? "Revoking..." : "Revoke"}
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
