"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "../lib/auth";

export default function RegisterPage() {
  const { register, user, loading } = useAuth();
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => { if (!loading && user) router.replace("/"); }, [loading, user, router]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(""); setBusy(true);
    try { await register(fullName, email, password); router.replace("/"); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Could not create your account."); }
    finally { setBusy(false); }
  }

  return <main className="flex min-h-screen items-center justify-center px-6 py-12">
    <section className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/80 p-8">
      <Link href="/" className="text-sm text-cyan-300">JobPilot AI</Link>
      <h1 className="mt-5 text-2xl font-semibold text-white">Create your account</h1>
      <p className="mt-2 text-sm text-slate-400">Your account starts with candidate access.</p>
      <form className="mt-6 space-y-4" onSubmit={submit}>
        <label className="block text-sm text-slate-300">Full name<input required maxLength={160} autoComplete="name" value={fullName} onChange={(event) => setFullName(event.target.value)} className="mt-2 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white" /></label>
        <label className="block text-sm text-slate-300">Email<input required type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} className="mt-2 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white" /></label>
        <label className="block text-sm text-slate-300">Password<input required type="password" minLength={12} maxLength={128} autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} className="mt-2 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white" /><span className="mt-1 block text-xs text-slate-500">Use 12 or more characters with uppercase, lowercase, a number, and a symbol.</span></label>
        {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
        <button disabled={busy} className="w-full rounded-lg bg-cyan-400 px-4 py-2.5 font-semibold text-slate-950 disabled:opacity-60">{busy ? "Creating account…" : "Create account"}</button>
      </form>
      <p className="mt-5 text-sm text-slate-400">Already registered? <Link className="text-cyan-300 hover:underline" href="/login">Sign in</Link></p>
    </section>
  </main>;
}
