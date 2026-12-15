import type { ReactNode } from "react";
import { RedirectIfAuthenticated } from "@/lib/auth";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <RedirectIfAuthenticated>
      <div className="grid min-h-screen place-items-center bg-[#f5f5f7] p-4">
        <div className="w-full max-w-sm rounded-lg border border-slate-200 bg-white p-6">
          <div className="mb-5 flex items-center gap-2 font-semibold">
            <span className="grid h-7 w-7 place-items-center rounded-md bg-[#0071e3] text-sm text-white">K</span>KMS
          </div>
          {children}
        </div>
      </div>
    </RedirectIfAuthenticated>
  );
}
