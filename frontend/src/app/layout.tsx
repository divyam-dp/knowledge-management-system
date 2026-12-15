import type { ReactNode } from "react";
import { Geist } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import { KMSProvider } from "@/lib/store";

const geist = Geist({ subsets: ["latin"] });
export const metadata = { title: "KMS" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className={`${geist.className} bg-[#f5f5f7] text-slate-900 antialiased`}>
        <AuthProvider>
          <KMSProvider>{children}</KMSProvider>
        </AuthProvider>
      </body>
    </html>
  );
}
