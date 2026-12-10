import Link from "next/link";
import { input } from "@/components/ui";

export default function Page() {
  return (
    <>
      <h1 className="mb-4 text-xl font-semibold">Create account</h1>
      <form action="/" className="space-y-3">
        <label className="block text-sm">Full name<input required className={`${input} mt-1 w-full`} /></label>
        <label className="block text-sm">Email<input type="email" required className={`${input} mt-1 w-full`} /></label>
        <label className="block text-sm">Password<input type="password" required className={`${input} mt-1 w-full`} /></label>
        <button className="w-full rounded-md bg-[#0071e3] py-2 text-sm font-medium text-white hover:bg-[#0077ed]">Create account</button>
      </form>
      <p className="mt-4 text-center text-sm"><Link href="/sign-in" className="text-blue-700 hover:underline">Already have an account? Sign in</Link></p>
    </>
  );
}
