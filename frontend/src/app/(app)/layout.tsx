import type { ReactNode } from "react";
import Shell from "@/components/Shell";
import { RequireAuth } from "@/lib/auth";

export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <RequireAuth mode="app">
      <Shell>{children}</Shell>
    </RequireAuth>
  );
}
