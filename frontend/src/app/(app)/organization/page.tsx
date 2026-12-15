"use client";

import { useEffect, useState } from "react";
import { PageHeader, RoleBadge, td, th } from "@/components/ui";
import { PERMISSIONS } from "@/lib/data";
import { apiRequest } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useKMS } from "@/lib/store";
import { Role } from "@/lib/types";

const ROLES: Role[] = ["OWNER", "ADMIN", "MEMBER", "VIEWER"];

export default function Organization() {
  const { items } = useKMS();
  const { user, token } = useAuth();
  const [name, setName] = useState("");
  const role = user?.role ?? "MEMBER";

  useEffect(() => {
    if (!token || !user?.organization_id) {
      return;
    }
    let cancelled = false;
    apiRequest<{ id: string; name: string }>(`/organizations/${user.organization_id}`, { token })
      .then((organization) => {
        if (!cancelled) setName(organization.name);
      })
      .catch(() => {
        if (!cancelled) setName("");
      });
    return () => {
      cancelled = true;
    };
  }, [token, user?.organization_id]);

  return (
    <div className="max-w-3xl">
      <PageHeader title="Organization" />
      <section className="mb-6 rounded-2xl border border-black/5 shadow-sm bg-white p-4 text-sm">
        <div className="text-lg font-semibold">{name || "Organization"}</div>
        <div className="mt-1 flex items-center gap-2 text-slate-500">Your role <RoleBadge role={role} /> · {items.filter((i) => i.kind === "file" && !i.deleted).length} documents</div>
      </section>
      <h2 className="mb-2 text-sm font-medium text-slate-500">Permission matrix</h2>
      <table className="w-full rounded-2xl border border-black/5 shadow-sm bg-white">
        <thead className="border-b border-slate-200 bg-slate-50"><tr><th className={th}>Permission</th>{ROLES.map((r) => <th key={r} className={`${th} text-center`}>{r}</th>)}</tr></thead>
        <tbody>
          {PERMISSIONS.map(([p, v]) => (
            <tr key={p} className="border-b border-slate-100">
              <td className={td}>{p}</td>
              {v.map((ok, n) => <td key={n} className={`${td} text-center ${ok ? "text-blue-600" : "text-slate-300"}`}>{ok ? "✓" : "—"}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
