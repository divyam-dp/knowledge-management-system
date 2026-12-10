import { Activity, Item, Member, Role } from "./types";

export const ORGS: { name: string; role: Role }[] = [
  { name: "Acme Corp", role: "OWNER" },
  { name: "Globex", role: "MEMBER" },
  { name: "Initech", role: "VIEWER" },
];

export const ITEMS: Item[] = [
  { id: "f1", name: "Policies", kind: "folder", parent: null, scope: "mine", owner: "You", modified: "Dec 8, 2026" },
  { id: "f2", name: "Engineering", kind: "folder", parent: null, scope: "mine", owner: "You", modified: "Dec 5, 2026" },
  { id: "f3", name: "HR", kind: "folder", parent: "f1", scope: "mine", owner: "You", modified: "Dec 2, 2026" },
  { id: "d1", name: "Leave Policy.pdf", kind: "file", ext: "pdf", size: "1.2 MB", parent: "f3", scope: "mine", owner: "You", modified: "Dec 2, 2026", status: "Indexed" },
  { id: "d2", name: "Security Handbook.docx", kind: "file", ext: "docx", size: "840 KB", parent: "f1", scope: "mine", owner: "You", modified: "Dec 8, 2026", status: "Indexed" },
  { id: "d3", name: "API Design Guide.pdf", kind: "file", ext: "pdf", size: "2.4 MB", parent: "f2", scope: "mine", owner: "You", modified: "Dec 5, 2026", status: "Processing" },
  { id: "d4", name: "Q4 Budget.xlsx", kind: "file", ext: "xlsx", size: "310 KB", parent: null, scope: "mine", owner: "You", modified: "Dec 9, 2026", status: "Ready" },
  { id: "s1", name: "Onboarding Checklist.docx", kind: "file", ext: "docx", size: "96 KB", parent: null, scope: "shared", owner: "Priya Nair", modified: "Dec 1, 2026", status: "Indexed" },
  { id: "s2", name: "Brand Guidelines.pdf", kind: "file", ext: "pdf", size: "5.8 MB", parent: null, scope: "shared", owner: "Marco Diaz", modified: "Nov 28, 2026", status: "Ready" },
  { id: "x1", name: "Old Roadmap.pptx", kind: "file", ext: "pptx", size: "3.1 MB", parent: null, scope: "mine", owner: "You", modified: "Oct 4, 2026", status: "Indexed", deleted: { by: "You", at: "Dec 7, 2026" } },
];

export const MEMBERS: Member[] = [
  { id: "m1", name: "Alex Morgan (You)", email: "alex@acme.com", role: "OWNER", joined: "Jan 2025" },
  { id: "m2", name: "Priya Nair", email: "priya@acme.com", role: "ADMIN", joined: "Mar 2025" },
  { id: "m3", name: "Marco Diaz", email: "marco@acme.com", role: "MEMBER", joined: "Jul 2025" },
  { id: "m4", name: "Lena Fischer", email: "lena@acme.com", role: "VIEWER", joined: "Nov 2026" },
];

export const ACTIVITY: Activity[] = [
  { id: "a1", day: "Today", cat: "Documents", text: "You uploaded Q4 Budget.xlsx", time: "10:42" },
  { id: "a2", day: "Today", cat: "Members", text: "Lena Fischer joined as VIEWER", time: "09:15" },
  { id: "a3", day: "Yesterday", cat: "Documents", text: "You deleted Old Roadmap.pptx", time: "16:03" },
  { id: "a4", day: "Yesterday", cat: "Folders", text: "Priya Nair created folder HR", time: "11:20" },
  { id: "a5", day: "Dec 5, 2026", cat: "Organization", text: "Organization name changed to Acme Corp", time: "14:48" },
];

export const PERMISSIONS: [string, boolean[]][] = [
  ["View documents", [true, true, true, true]],
  ["Upload & edit", [true, true, true, false]],
  ["Delete documents", [true, true, false, false]],
  ["Manage members", [true, true, false, false]],
  ["Edit organization", [true, false, false, false]],
];
