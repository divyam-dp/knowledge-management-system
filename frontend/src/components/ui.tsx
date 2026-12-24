import { ReactNode } from "react";
import { Role, Status } from "@/lib/types";

const P = {
  home: "M3 11l9-8 9 8M5 10v10h14V10",
  sparkle: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z",
  clock: "M12 7v5l3 2M21 12a9 9 0 11-18 0 9 9 0 0118 0z",
  doc: "M7 3h7l5 5v13H7zM14 3v5h5",
  trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
  building: "M5 21V4h9v17M14 9h5v12M3 21h18M8 8h3M8 12h3M8 16h3",
  users: "M16 20v-1a4 4 0 00-4-4H7a4 4 0 00-4 4v1M9.5 11a3.5 3.5 0 100-7 3.5 3.5 0 000 7zM21 20v-1a4 4 0 00-3-3.9M16 4.1a3.5 3.5 0 010 6.8",
  search: "M11 19a8 8 0 100-16 8 8 0 000 16zM21 21l-4.3-4.3",
  bell: "M6 16v-5a6 6 0 1112 0v5l2 2H4zM10 21h4",
  folder: "M3 6a2 2 0 012-2h4l2 2h8a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2z",
  plus: "M12 5v14M5 12h14",
  upload: "M12 16V4M7 9l5-5 5 5M4 20h16",
  scissors: "M6 9a3 3 0 100-6 3 3 0 000 6zM6 21a3 3 0 100-6 3 3 0 000 6zM8 8l12 11M8 16L20 5",
  copy: "M9 9h11v11H9zM5 15V5h10",
  clipboard: "M9 4h6v3H9zM7 5H5v16h14V5h-2",
  move: "M5 12h14M13 6l6 6-6 6",
  edit: "M4 20h4L19 9l-4-4L4 16zM13 7l4 4",
  info: "M12 8h.01M11 12h1v5h1M21 12a9 9 0 11-18 0 9 9 0 0118 0z",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  grid: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
  x: "M6 6l12 12M18 6L6 18",
  right: "M9 6l6 6-6 6",
  down: "M6 9l6 6 6-6",
  panel: "M4 5h16v14H4zM9 5v14",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 100-6 3 3 0 000 6z",
  download: "M12 4v12M7 11l5 5 5-5M4 20h16",
  share: "M15 8a3 3 0 100-6 3 3 0 000 6zM6 15a3 3 0 100-6 3 3 0 000 6zM15 22a3 3 0 100-6 3 3 0 000 6zM8.6 10.5l3.8-2.1M8.6 13.5l3.8 2.1",
  sort: "M8 3v18m0 0 3-3m-3 3-3-3M16 21V3m0 0-3 3m3-3 3 3",
  filter: "M4 5h16l-6.5 7.5v5L10 19v-6.5z",
  table: "M3 5h18v14H3zM3 10h18M9 5v14M15 5v14",
  dots: "M5 12h.01M12 12h.01M19 12h.01",
};
export type IconName = keyof typeof P;

export function Icon({ name, className = "h-4 w-4" }: { name: IconName; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
      <path d={P[name]} />
    </svg>
  );
}

const TONE: Record<string, string> = {
  pdf: "bg-red-50 text-red-600", docx: "bg-blue-50 text-blue-600",
  xlsx: "bg-emerald-50 text-emerald-600", pptx: "bg-orange-50 text-orange-600",
};

/** File / folder tile. Pass "folder" as ext for folders. */
export function glyph(ext?: string, big?: boolean) {
  const box = big ? "h-14 w-14 rounded-2xl" : "h-6 w-6 rounded-md";
  const base = `mr-1.5 inline-grid shrink-0 place-items-center align-middle ${box}`;
  if (ext === "folder")
    return <span className={`${base} bg-amber-50 text-amber-500`}><Icon name="folder" className={big ? "h-7 w-7" : "h-3.5 w-3.5"} /></span>;
  return <span className={`${base} font-semibold uppercase ${big ? "text-sm" : "text-[9px]"} ${TONE[ext ?? ""] ?? "bg-slate-100 text-slate-500"}`}>{(ext ?? "file").slice(0, 4)}</span>;
}

export function Btn({ children, onClick, disabled, primary, danger, title, icon, className = "", type = "button" }: {
  children?: ReactNode; onClick?: () => void; disabled?: boolean; primary?: boolean; danger?: boolean; title?: string; icon?: IconName; className?: string; type?: "button" | "submit";
}) {
  const tone = primary
    ? "bg-[#0071e3] text-white hover:bg-[#0077ed]"
    : danger
    ? "bg-black/[0.05] text-red-600 hover:bg-red-50"
    : "bg-black/[0.05] text-slate-800 hover:bg-black/[0.09]";
  return (
    <button type={type} title={title} disabled={disabled} onClick={onClick}
      className={`inline-flex h-8 items-center gap-1.5 rounded-full px-3.5 text-sm font-medium transition-colors disabled:pointer-events-none disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 ${tone} ${className}`}>
      {icon && <Icon name={icon} />}{children}
    </button>
  );
}

export function StatusBadge({ s }: { s?: Status }) {
  if (!s) return null;
  const dot = s === "Processing" ? "bg-amber-500" : s === "Ready" ? "bg-blue-500" : "bg-emerald-500";
  return <span className="inline-flex items-center gap-1.5 text-xs text-slate-600"><span className={`h-1.5 w-1.5 rounded-full ${dot}`} />{s}</span>;
}

export function RoleBadge({ role }: { role: Role }) {
  return <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">{role}</span>;
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-[28px] font-semibold tracking-tight">{title}</h1>
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  );
}

export const th = "px-4 py-2.5 text-left text-xs font-medium text-slate-500";
export const td = "px-4 py-3 text-sm";
export const input = "h-8 rounded-lg bg-white px-3 text-sm ring-1 ring-inset ring-black/10 outline-none focus:ring-2 focus:ring-blue-600";
