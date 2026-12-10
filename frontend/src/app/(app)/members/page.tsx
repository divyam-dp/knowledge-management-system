"use client";
import { useState } from "react";
import { Btn, input, PageHeader, RoleBadge, td, th } from "@/components/ui";
import { MEMBERS } from "@/lib/data";
import { useKMS } from "@/lib/store";
import { Role } from "@/lib/types";

export default function Members() {
  const { role } = useKMS();
  const [filter, setFilter] = useState<"" | Role>("");
  const [list, setList] = useState(MEMBERS);
  const admin = role === "OWNER" || role === "ADMIN";
  const rows = list.filter((m) => !filter || m.role === filter);

  return (
    <div>
      <PageHeader title="Members">
        <select value={filter} onChange={(e) => setFilter(e.target.value as "" | Role)} className={input} aria-label="Role filter">
          <option value="">All roles</option><option>OWNER</option><option>ADMIN</option><option>MEMBER</option><option>VIEWER</option>
        </select>
        <Btn primary disabled={!admin}>Invite member</Btn>
      </PageHeader>
      <table className="w-full rounded-2xl border border-black/5 shadow-sm bg-white">
        <thead className="border-b border-slate-200 bg-slate-50"><tr><th className={th}>Name</th><th className={th}>Email</th><th className={th}>Role</th><th className={th}>Joined</th><th className={th}>Actions</th></tr></thead>
        <tbody>
          {rows.map((m) => {
            const locked = !admin || m.role === "OWNER" || (role === "ADMIN" && m.role === "ADMIN");
            return (
              <tr key={m.id} className="border-b border-slate-100">
                <td className={td}>{m.name}</td>
                <td className={`${td} text-slate-500`}>{m.email}</td>
                <td className={td}>
                  {locked ? <RoleBadge role={m.role} /> : (
                    <select value={m.role} className={input} aria-label={`Role for ${m.name}`}
                      onChange={(e) => setList(list.map((x) => (x.id === m.id ? { ...x, role: e.target.value as Role } : x)))}>
                      <option>ADMIN</option><option>MEMBER</option><option>VIEWER</option>
                    </select>
                  )}
                </td>
                <td className={`${td} text-slate-500`}>{m.joined}</td>
                <td className={td}>{!locked && <button className="text-red-600" onClick={() => setList(list.filter((x) => x.id !== m.id))}>Remove</button>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
