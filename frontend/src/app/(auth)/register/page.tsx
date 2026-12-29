"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { FormEvent } from "react";
import { input } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";


export default function RegisterForm() {
  const router = useRouter();
  const { signup } = useAuth();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  // const [organizationName, setOrganizationName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(false);

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    setSuccess("");

    const name = fullName.trim();
    const normalizedEmail = email.trim().toLowerCase();
    // const normalizedOrg = organizationName.trim();

    if (name.length < 2) {
      setError("Full name must be at least 2 characters.");
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalizedEmail)) {
      setError("Enter a valid email address.");
      return;
    }
    // if (normalizedOrg.length < 1) {
    //   setError("Organization name is required.");
    //   return;
    // }
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }

    setLoading(true);
    try {
      await signup(name, normalizedEmail, password);  
      // normalizedOrg);
      setSuccess("Account created successfully. Redirecting to sign in...");
      router.push("/sign-in?registered=1");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to create your account. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <h1 className="mb-4 text-xl font-semibold">Create account</h1>
      <form className="space-y-3" onSubmit={onSubmit} noValidate>
        <label className="block text-sm">
          Full name
          <input
            required
            autoComplete="name"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            className={`${input} mt-1 w-full`}
          />
        </label>
        <label className="block text-sm">
          Email
          <input
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className={`${input} mt-1 w-full`}
          />
        </label>
        {/* <label className="block text-sm">
          Organization name
          <input
            required
            autoComplete="organization"
            // value={organizationName}
            // onChange={(e) => setOrganizationName(e.target.value)}
            className={`${input} mt-1 w-full`}
          />
        </label> */}
        <label className="block text-sm">
          Password
          <input
            type="password"
            required
            autoComplete="new-password"
            minLength={8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={`${input} mt-1 w-full`}
          />
        </label>
        {error && (
          <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
            {error}
          </p>
        )}
        {success && (
          <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700" role="status">
            {success}
          </p>
        )}
        <button
          type="submit"
          disabled={loading}
          className="w-full rounded-md bg-[#0071e3] py-2 text-sm font-medium text-white hover:bg-[#0077ed] disabled:cursor-not-allowed disabled:opacity-60"
        >
          {loading ? "Creating account..." : "Create account"}
        </button>
      </form>
      <p className="mt-4 text-center text-sm">
        <Link href="/sign-in" className="text-blue-700 hover:underline">
          Already have an account? Sign in
        </Link>
      </p>
    </>
  );
}
