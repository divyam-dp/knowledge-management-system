"use client";
import { Btn, input, PageHeader } from "@/components/ui";

export default function Settings() {
  return (
    <div className="max-w-lg">
      <PageHeader title="Account settings" />
      <form className="space-y-4 rounded-2xl border border-black/5 shadow-sm bg-white p-4" onSubmit={(e) => e.preventDefault()}>
        <label className="block text-sm">Full name<input defaultValue="Alex Morgan" className={`${input} mt-1 w-full`} /></label>
        <label className="block text-sm">Email<input type="email" defaultValue="alex@acme.com" className={`${input} mt-1 w-full`} /></label>
        <label className="block text-sm">New password<input type="password" className={`${input} mt-1 w-full`} /></label>
        <Btn primary>Save changes</Btn>
      </form>
    </div>
  );
}
