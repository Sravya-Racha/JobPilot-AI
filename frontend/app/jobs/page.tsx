"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useAuth } from "../lib/auth";

type Job = { id: string; title: string; organization: string; description: string | null; location: string | null; employment_type: string | null; application_url: string | null; source_url: string; category: string; application_deadline: string | null; discovered_at: string; source_metadata: Record<string, unknown>; government_details?: { advertisement_number: string | null; recruiting_body: string | null; review_required: boolean } | null };
type Page = { items: Job[]; page: number; page_size: number; total: number };
export default function JobsPage() {
  const { user, loading, authenticatedFetch } = useAuth();
  const router = useRouter();
  const [category, setCategory] = useState<"technology" | "government">("technology");
  const [q, setQ] = useState(""); const [location, setLocation] = useState(""); const [page, setPage] = useState<Page | null>(null); const [pageNumber, setPageNumber] = useState(1); const [busy, setBusy] = useState(true); const [error, setError] = useState("");
  const load = useCallback(async () => {
    setBusy(true); setError("");
    const query = new URLSearchParams({ category, page: String(pageNumber), page_size: "20" });
    if (q.trim()) query.set("q", q.trim()); if (location.trim()) query.set("location", location.trim());
    try { const response = await authenticatedFetch(`/api/v1/jobs?${query}`); if (!response.ok) throw new Error("Could not load jobs"); setPage(await response.json() as Page); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not load jobs"); } finally { setBusy(false); }
  }, [authenticatedFetch, category, location, pageNumber, q]);
  useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);
  useEffect(() => { setCategory(new URLSearchParams(window.location.search).get("category") === "government" ? "government" : "technology"); }, []);
  useEffect(() => { if (user) void load(); }, [user, load]);
  if (loading || !user) return <main className="p-10 text-slate-400">Loading jobs…</main>;
  return <main className="mx-auto min-h-screen max-w-6xl px-5 py-10">
    <Link href="/" className="text-sm text-cyan-300">← Dashboard</Link>
    <div className="mt-5 flex flex-col justify-between gap-4 sm:flex-row sm:items-end"><div><p className={`text-xs uppercase tracking-[.2em] ${category === "government" ? "text-emerald-300" : "text-cyan-300"}`}>{category} discovery</p><h1 className="mt-2 text-3xl font-semibold text-white">{category === "government" ? "Government recruitment" : "Technology jobs"}</h1><p className="mt-2 text-sm text-slate-400">Source-attributed opportunities from configured public feeds.</p></div><div className="flex gap-2"><button onClick={() => { setCategory("technology"); router.push("/jobs?category=technology"); }} className={`rounded-lg px-3 py-2 text-sm ${category === "technology" ? "bg-cyan-900 text-cyan-100" : "bg-slate-800 text-slate-300"}`}>Technology</button><button onClick={() => { setCategory("government"); router.push("/jobs?category=government"); }} className={`rounded-lg px-3 py-2 text-sm ${category === "government" ? "bg-emerald-900 text-emerald-100" : "bg-slate-800 text-slate-300"}`}>Government</button></div></div>
    <form onSubmit={(e) => { e.preventDefault(); setPageNumber(1); void load(); }} className="mt-7 grid gap-3 rounded-2xl border border-slate-800 bg-slate-900 p-4 sm:grid-cols-[1fr_1fr_auto]"><input aria-label="Search jobs" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Title, employer, skills or keywords" className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm"/><input aria-label="Filter by location" value={location} onChange={(e) => setLocation(e.target.value)} placeholder="Location" className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm"/><button className="rounded-lg bg-cyan-700 px-5 py-2 text-sm font-medium text-white">Search</button></form>
    {error && <p role="alert" className="mt-5 rounded-lg border border-red-900 bg-red-950/50 p-4 text-sm text-red-200">{error}</p>}
    {busy ? <p className="mt-8 text-slate-400">Loading opportunities…</p> : page?.items.length ? <section className="mt-6 grid gap-4">{page.items.map((job) => <article key={job.id} className={`rounded-2xl border bg-slate-900/70 p-5 ${category === "government" ? "border-emerald-900/70" : "border-cyan-900/70"}`}><div className="flex flex-wrap items-start justify-between gap-3"><div><h2 className="text-lg font-semibold text-white"><Link href={`/jobs/${job.id}`} className="hover:text-cyan-200">{job.title}</Link></h2><p className="mt-1 text-sm text-slate-300">{job.government_details?.recruiting_body ?? job.organization}{job.location ? ` · ${job.location}` : ""}</p>{job.government_details?.advertisement_number && <p className="mt-2 text-xs text-emerald-200">Advertisement {job.government_details.advertisement_number}{job.government_details.review_required ? " · details need review" : ""}</p>}</div>{job.application_deadline && <p className="text-sm text-amber-200">Deadline: {new Date(job.application_deadline).toLocaleDateString()}</p>}</div>{job.description && <p className="mt-4 line-clamp-3 whitespace-pre-line text-sm leading-6 text-slate-400">{job.description.replace(/<[^>]*>/g, " ").slice(0, 600)}</p>}<div className="mt-4 flex flex-wrap items-center gap-4 text-xs text-slate-500"><span>Discovered {new Date(job.discovered_at).toLocaleString()}</span><a href={job.source_url} target="_blank" rel="noreferrer" className="text-slate-300 underline">Source</a>{job.application_url && <a href={job.application_url} target="_blank" rel="noreferrer" className="font-medium text-cyan-300 underline">Application page ↗</a>}</div></article>)}</section> : <p className="mt-10 rounded-xl border border-slate-800 p-8 text-center text-slate-400">No opportunities found. An administrator must configure and enable permitted sources.</p>}
    {!!page && <div className="mt-6 flex items-center justify-between text-sm text-slate-400"><span>{page.total} opportunities</span><div className="flex gap-2"><button disabled={pageNumber <= 1} onClick={() => setPageNumber((n) => n - 1)} className="rounded border border-slate-700 px-3 py-2 disabled:opacity-40">Previous</button><span className="px-2 py-2">Page {page.page}</span><button disabled={pageNumber * page.page_size >= page.total} onClick={() => setPageNumber((n) => n + 1)} className="rounded border border-slate-700 px-3 py-2 disabled:opacity-40">Next</button></div></div>}
  </main>;
}
