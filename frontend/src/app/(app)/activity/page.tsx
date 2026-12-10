"use client";
import { useState } from "react";
import { Btn, PageHeader } from "@/components/ui";
import { ACTIVITY } from "@/lib/data";

const CATS = ["All", "Documents", "Folders", "Organization", "Members"] as const;

export default function ActivityPage() {
  const [cat, setCat] = useState<(typeof CATS)[number]>("All");
  const list = ACTIVITY.filter((a) => cat === "All" || a.cat === cat);
  const days = [...new Set(list.map((a) => a.day))];
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader title="Activity">{CATS.map((c) => <Btn key={c} primary={cat === c} onClick={() => setCat(c)}>{c}</Btn>)}</PageHeader>
      {!days.length && <p className="rounded-2xl border border-black/5 shadow-sm bg-white p-8 text-center text-sm text-slate-500">No activity in this category.</p>}
      {days.map((d) => (
        <section key={d} className="mb-5">
          <h2 className="mb-2 text-sm font-medium text-slate-500">{d}</h2>
          <ul className="divide-y divide-slate-100 rounded-2xl border border-black/5 shadow-sm bg-white">
            {list.filter((a) => a.day === d).map((a) => (
              <li key={a.id} className="flex justify-between px-4 py-2.5 text-sm"><span>{a.text}</span><span className="text-slate-400">{a.time}</span></li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
