"use client";
import { Btn, input, PageHeader, RoleBadge } from "@/components/ui";
import { useAuth } from "@/lib/auth";

export default function Settings() {
  const { user } = useAuth();
  const role = user?.role ?? "MEMBER";

  return (
    <div className="max-w-lg">
      <PageHeader title="Account settings" />
      <form className="space-y-4 rounded-2xl border border-black/5 shadow-sm bg-white p-4" onSubmit={(e) => e.preventDefault()}>
        <p className="rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-500">
          Profile and password editing need backend endpoints that are not available yet
          (<code>PATCH /auth/me</code> and a password-change route). These values are read-only.
        </p>
        <label className="block text-sm">
          Full name
          <input readOnly value={user?.full_name ?? ""} className={`${input} mt-1 w-full bg-slate-50`} />
        </label>
        <label className="block text-sm">
          Email
          <input readOnly type="email" value={user?.email ?? ""} className={`${input} mt-1 w-full bg-slate-50`} />
        </label>
        <label className="block text-sm">
          User ID
          <input readOnly value={user?.id ?? ""} className={`${input} mt-1 w-full bg-slate-50`} />
        </label>
        <label className="block text-sm">
          Organization ID
          <input readOnly value={user?.organization_id ?? ""} className={`${input} mt-1 w-full bg-slate-50`} />
        </label>
        <div className="flex items-center justify-between text-sm">
          <span>Role</span>
          <RoleBadge role={role} />
        </div>
        <Btn primary disabled title="Profile updates are not supported by the backend yet">Save changes</Btn>
      </form>
    </div>
  );
}
