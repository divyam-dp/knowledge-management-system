"use client";
import { createContext, ReactNode, useContext, useState } from "react";
import { ITEMS, ORGS } from "./data";
import { Item, Role } from "./types";

interface Ctx {
  items: Item[];
  org: number;
  setOrg: (n: number) => void;
  role: Role;
  inspected: Item | null;
  inspect: (i: Item | null) => void;
  update: (ids: string[], patch: Partial<Item>) => void;
  trash: (ids: string[]) => void;
  restore: (ids: string[]) => void;
  purge: (ids: string[]) => void;
  add: (i: Item) => void;
}

const KMS = createContext<Ctx | null>(null);

export function KMSProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Item[]>(ITEMS);
  const [org, setOrg] = useState(0);
  const [inspected, inspect] = useState<Item | null>(null);

  const withChildren = (ids: string[]): string[] => {
    const out = new Set(ids);
    let grew = true;
    while (grew) {
      grew = false;
      for (const i of items) if (i.parent && out.has(i.parent) && !out.has(i.id)) { out.add(i.id); grew = true; }
    }
    return [...out];
  };

  const update = (ids: string[], patch: Partial<Item>) =>
    setItems((p) => p.map((i) => (ids.includes(i.id) ? { ...i, ...patch } : i)));

  const value: Ctx = {
    items, org, setOrg, role: ORGS[org].role, inspected, inspect, update,
    trash: (ids) => {
      const all = withChildren(ids);
      update(all, { deleted: { by: "You", at: "Just now" } });
      inspect(null);
    },
    restore: (ids) => update(withChildren(ids), { deleted: undefined }),
    purge: (ids) => { const all = withChildren(ids); setItems((p) => p.filter((i) => !all.includes(i.id))); },
    add: (i) => setItems((p) => [...p, i]),
  };
  return <KMS.Provider value={value}>{children}</KMS.Provider>;
}

export function useKMS() {
  const c = useContext(KMS);
  if (!c) throw new Error("useKMS must be used inside KMSProvider");
  return c;
}
