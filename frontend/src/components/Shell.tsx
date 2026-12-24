"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useKMS } from "@/lib/store";
import Inspector from "./Inspector";
import { glyph, Icon, IconName, RoleBadge } from "./ui";

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

const NAV: [string, string, IconName][] = [
  ["/", "Home", "home"], ["/assistant", "Knowledge Assistant", "sparkle"], ["/activity", "Activity", "clock"],
  ["/documents", "Documents", "doc"], ["/recycle-bin", "Recycle Bin", "trash"],
  ["/organization", "Organization", "building"], ["/members", "Members", "users"],
];

export default function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const { items, inspect, error, clearError } = useKMS();
  const { user, token, session, logout } = useAuth();
  const [collapsed, setCollapsed] = useState(false);
  const [mobile, setMobile] = useState(false);
  const [search, setSearch] = useState(false);
  const [q, setQ] = useState("");
  const [pop, setPop] = useState<"" | "bell" | "user">("");
  const [organizationName, setOrganizationName] = useState("");

  const role = user?.role ?? null;
  const visibleNav = session?.onboarding
    ? NAV.filter(([href]) => href === "/organization")
    : NAV;
  const displayName = user?.full_name ?? "";
  const displayEmail = user?.email ?? "";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setSearch(true); }
      if (e.key === "Escape") { setSearch(false); setPop(""); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!token || !user?.organization_id) {
      return;
    }
    let cancelled = false;
    apiRequest<{ id: string; name: string }>(`/organizations/${user.organization_id}`, { token })
      .then((organization) => {
        if (!cancelled) setOrganizationName(organization.name);
      })
      .catch(() => {
        if (!cancelled) setOrganizationName("");
      });
    return () => {
      cancelled = true;
    };
  }, [token, user?.organization_id]);

  const signOut = () => {
    logout();
    setPop("");
    router.replace("/sign-in");
  };

  const hits = q ? items.filter((i) => !i.deleted && i.name.toLowerCase().includes(q.toLowerCase())).slice(0, 6) : [];
  const menu = "absolute right-0 top-full z-40 mt-2 w-72 rounded-2xl bg-white/95 p-2 shadow-xl ring-1 ring-black/5 backdrop-blur-xl";
  const hide = collapsed ? "sm:hidden" : "";

  return (
    <div className="flex h-screen overflow-hidden bg-[radial-gradient(circle,rgba(0,0,0,0.07)_1px,transparent_1px)] [background-size:18px_18px]" onClick={() => setPop("")}>
      {mobile && <div className="fixed inset-0 z-30 bg-black/20 sm:hidden" onClick={() => setMobile(false)} />}
      <nav className={`${mobile ? "fixed inset-y-0 left-0 z-40 flex sm:relative sm:inset-auto sm:z-auto" : "hidden sm:flex"} min-h-0 w-64 shrink-0 flex-col overflow-hidden border-r border-black/5 bg-white/80 backdrop-blur-xl transition-[width] duration-300 sm:w-56 md:w-64 ${collapsed ? "sm:w-[76px]" : ""}`}>
        <div className={`flex shrink-0 items-center gap-3 px-4 py-4 text-[15px] font-semibold tracking-tight ${collapsed ? "sm:flex-col sm:px-0" : ""}`}>
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[10px] bg-slate-900 text-sm text-white">K</span>
          <span className={hide}>KMS</span>
          <button onClick={(e) => { e.stopPropagation(); setCollapsed(!collapsed); }} className={`hidden h-9 w-9 place-items-center rounded-full text-slate-500 hover:bg-black/[0.06] hover:text-slate-900 sm:grid ${collapsed ? "" : "ml-auto"}`} aria-label="Toggle sidebar" title="Toggle sidebar"><Icon name="panel" /></button>
        </div>
        <ul className="min-h-0 flex-1 space-y-1 overflow-y-auto px-3 py-2">
          {visibleNav.map(([href, label, icon]) => {
            const on = href === "/" ? path === "/" : path.startsWith(href);
            return (
              <li key={href}>
                <Link href={href} title={label} onClick={() => { setMobile(false); setPop(""); }}
                  className={`flex items-center gap-3 rounded-xl px-3 py-1.5 text-[13px] transition-colors ${collapsed ? "sm:justify-center sm:px-0" : ""} ${on ? "bg-black/[0.06] font-medium text-slate-900" : "text-slate-500 hover:bg-black/[0.04] hover:text-slate-900"}`}>
                  <Icon name={icon} className={`h-4 w-4 shrink-0 ${on ? "text-[#0071e3]" : ""}`} />
                  <span className={hide}>{label}</span>
                </Link>
              </li>
            );
          })}
        </ul>
        <div className="shrink-0 p-3">
          {collapsed && (
            <div title={`${organizationName || "Organization"} · ${role ?? "Join an organization"}`}
              className="mx-auto hidden h-10 w-10 place-items-center rounded-2xl bg-black/5 text-sm font-semibold sm:grid">
              {(organizationName || "O")[0].toUpperCase()}
            </div>
          )}
          <div className={`rounded-2xl bg-black/[0.04] p-3 ${hide}`}>
            <div className="rounded-lg bg-white px-3 py-2 ring-1 ring-inset ring-black/10">
              <div className="flex min-w-0 items-center justify-between gap-2">
                <div
                  className="min-w-0 truncate text-sm font-medium"
                  title={displayName || "Account"}
                >
                  {displayName || "Account"}
                </div>
                {role ? <RoleBadge role={role} /> : null}
              </div>
              <div
                aria-label="Organization"
                title={organizationName || "Organization"}
                className="mt-1 truncate text-xs text-slate-500"
              >
                {organizationName || (session?.onboarding ? "Join an organization" : "Organization")}
              </div>
            </div>
          </div>
        </div>
      </nav>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 shrink-0 items-center gap-3 px-6 md:px-8">
          <button onClick={(e) => { e.stopPropagation(); setMobile(true); }} className="grid h-9 w-9 place-items-center rounded-full text-slate-600 hover:bg-black/[0.06] sm:hidden" aria-label="Open menu"><Icon name="list" /></button>
          <button onClick={(e) => { e.stopPropagation(); setSearch(true); setPop(""); }} className="flex h-10 w-full max-w-xl items-center gap-2 rounded-full bg-black/[0.05] px-4 text-sm text-slate-500 transition hover:bg-black/[0.08]">
            <Icon name="search" className="h-4 w-4" /><span className="flex-1 text-left">Search</span>
            <kbd className="hidden text-[10px] text-slate-400 sm:inline">Ctrl K</kbd>
          </button>
          <div className="ml-auto flex items-center gap-2">
            <div className="relative">
              <button onClick={(e) => { e.stopPropagation(); setPop(pop === "bell" ? "" : "bell"); }} className="grid h-9 w-9 place-items-center rounded-full text-slate-600 hover:bg-black/[0.06]" aria-label="Notifications"><Icon name="bell" /></button>
              {pop === "bell" && (
                <div className={menu} onClick={(e) => e.stopPropagation()}>
                  <p className="px-3 py-2.5 text-sm font-medium">Notifications</p>
                  <p className="rounded-xl px-3 py-2.5 text-sm text-slate-600 hover:bg-black/[0.04]">You&apos;re all caught up.</p>
                </div>
              )}
            </div>
            <div className="relative">
              <button onClick={(e) => { e.stopPropagation(); setPop(pop === "user" ? "" : "user"); }} className="grid h-9 w-9 place-items-center rounded-full bg-slate-900 text-[11px] font-medium text-white" aria-label="Profile menu">{initials(displayName)}</button>
              {pop === "user" && (
                <div className={menu} onClick={(e) => e.stopPropagation()}>
                  <p className="px-3 py-2.5 text-sm font-medium">{displayName || "Account"}<br /><span className="text-xs font-normal text-slate-500">{displayEmail}</span></p>
                  <Link href="/settings" onClick={() => setPop("")} className="block rounded-xl px-3 py-2.5 text-sm hover:bg-black/[0.04]">Settings</Link>
                  <button type="button" onClick={signOut} className="block w-full rounded-xl px-3 py-2.5 text-left text-sm hover:bg-black/[0.04]">Sign out</button>
                </div>
              )}
            </div>
          </div>
        </header>
        {error && (
          <div className="mx-6 mt-2 flex items-start justify-between gap-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700 md:mx-8" role="alert">
            <span className="min-w-0 break-words">{error}</span>
            <button type="button" onClick={(e) => { e.stopPropagation(); clearError(); }} className="shrink-0 text-xs font-medium text-red-500 hover:text-red-700">Dismiss</button>
          </div>
        )}
        <main className={`min-h-0 flex-1 ${path === "/" ? "overflow-visible" : "overflow-auto"} px-6 py-6 md:px-8 md:py-8`}>{children}</main>
      </div>

      <Inspector />

      {search && (
        <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/20 px-4 pt-28 backdrop-blur-sm" onClick={() => setSearch(false)}>
          <div className="w-full max-w-xl overflow-hidden rounded-3xl bg-white/95 shadow-2xl ring-1 ring-black/5 backdrop-blur-xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-3 border-b border-black/5 px-5 text-slate-400"><Icon name="search" className="h-5 w-5" />
              <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search documents and folders" className="w-full bg-transparent py-4 text-base text-slate-900 outline-none" />
            </div>
            <ul className="max-h-80 overflow-auto p-2">
              {hits.map((i) => (
                <li key={i.id}>
                  <button className="flex w-full items-center gap-2 rounded-2xl px-3 py-3 text-left text-sm hover:bg-black/[0.05]" onClick={() => { inspect(i); setSearch(false); setQ(""); setPop(""); }}>
                    {glyph(i.kind === "folder" ? "folder" : i.ext)}{i.name}
                  </button>
                </li>
              ))}
              {q && !hits.length && <li className="px-3 py-8 text-center text-sm text-slate-500">No results for “{q}”.</li>}
              {!q && <li className="px-3 py-8 text-center text-sm text-slate-500">Type to search your workspace.</li>}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}
