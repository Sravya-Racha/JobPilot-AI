"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Activity, ArrowUpRight, Bell, BriefcaseBusiness, CalendarClock, ChevronLeft, ChevronRight, Code2, Landmark, LayoutDashboard, RefreshCw, Search, ShieldCheck, SlidersHorizontal, Sparkles } from "lucide-react";
import { useAuth } from "../lib/auth";

type Job = { id: string; title: string; organization: string; description: string | null; location: string | null; employment_type: string | null; application_url: string | null; source_url: string; category: string; application_deadline: string | null; discovered_at: string; source_metadata: Record<string, unknown>; government_details?: { advertisement_number: string | null; recruiting_body: string | null; vacancy_count?: number | null; review_required: boolean } | null };
type Page = { items: Job[]; page: number; page_size: number; total: number };
type Overview = { totals: { all: number; technology: number; government: number; closing_soon: number }; sources: { total: number; enabled: number; failed: number; awaiting_configuration: number }; last_successful_discovery: string | null; recent_jobs: Job[]; discovery_configured: boolean };
const date = (value: string | null) => value ? new Date(value).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "Not published";

export default function JobsPage() {
  const { user, loading, authenticatedFetch, logout } = useAuth();
  const router = useRouter();
  const [category, setCategory] = useState<"all" | "technology" | "government">("all");
  const [q, setQ] = useState("");
  const [location, setLocation] = useState("");
  const [page, setPage] = useState<Page | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [pageNumber, setPageNumber] = useState(1);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setBusy(true); setError("");
    try {
      const query = new URLSearchParams({ page: String(pageNumber), page_size: "20" });
      if (category !== "all") query.set("category", category);
      if (q.trim()) query.set("q", q.trim());
      if (location.trim()) query.set("location", location.trim());
      const [jobsResponse, overviewResponse] = await Promise.all([
        authenticatedFetch(`/api/v1/jobs?${query}`),
        authenticatedFetch("/api/v1/jobs/discovery/overview"),
      ]);
      if (!jobsResponse.ok) throw new Error("Could not load opportunities. Please retry.");
      setPage(await jobsResponse.json() as Page);
      if (overviewResponse.ok) setOverview(await overviewResponse.json() as Overview);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not load opportunities."); }
    finally { setBusy(false); }
  }, [authenticatedFetch, category, location, pageNumber, q]);

  useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);
  useEffect(() => { const selected = new URLSearchParams(window.location.search).get("category"); if (selected === "government" || selected === "technology") setCategory(selected); }, []);
  useEffect(() => { if (user) void load(); }, [user, load]);

  const jobs = page?.items ?? [];
  const tabs = [{ id: "all", label: "All opportunities", count: overview?.totals.all }, { id: "technology", label: "Technology", count: overview?.totals.technology }, { id: "government", label: "Government", count: overview?.totals.government }];
  const sourceStatus = overview?.sources.enabled ? `${overview.sources.enabled} sources active` : "Sources need setup";

  if (loading || !user) return <main className="flex min-h-screen items-center justify-center bg-[#080d18] text-sm text-slate-400">Loading JobPilot…</main>;

  return <main className="min-h-screen bg-[#080d18] text-slate-100">
    <div className="mx-auto flex min-h-screen max-w-[1500px]">
      <aside className="hidden w-64 shrink-0 border-r border-white/[0.07] bg-[#0b1220] px-5 py-7 lg:flex lg:flex-col">
        <Link href="/" className="flex items-center gap-3"><span className="grid h-10 w-10 place-items-center rounded-xl bg-cyan-400 text-slate-950"><Sparkles size={21}/></span><span><span className="block text-base font-semibold">JobPilot AI</span><span className="block text-[11px] text-slate-500">Career intelligence</span></span></Link>
        <p className="mb-3 mt-10 px-3 text-[10px] font-semibold uppercase tracking-[.2em] text-slate-600">Workspace</p>
        <nav className="space-y-1 text-sm">
          <NavItem href="/" icon={<LayoutDashboard size={17}/>} label="Overview"/>
          <NavItem href="/jobs" icon={<BriefcaseBusiness size={17}/>} label="All opportunities" active/>
          <NavItem href="/jobs?category=government" icon={<Landmark size={17}/>} label="Government jobs"/>
          <NavItem href="/jobs?category=technology" icon={<Code2 size={17}/>} label="Technology jobs"/>
          <NavItem href="/matches" icon={<Sparkles size={17}/>} label="Recommended for me"/>
          <NavItem href="/applications" icon={<CalendarClock size={17}/>} label="My applications"/>
        </nav>
        <p className="mb-3 mt-9 px-3 text-[10px] font-semibold uppercase tracking-[.2em] text-slate-600">My workspace</p>
        <nav className="space-y-1 text-sm">
          <NavItem href="/profile" icon={<ShieldCheck size={17}/>} label="Profile & eligibility"/>
          <NavItem href="/resumes" icon={<BriefcaseBusiness size={17}/>} label="Resume manager"/>
          <NavItem href="/agents" icon={<Activity size={17}/>} label="AI agent workspace"/>
          <NavItem href="/notifications" icon={<Bell size={17}/>} label="Notifications"/>
        </nav>
        <div className="mt-auto rounded-xl border border-white/[0.08] bg-white/[0.03] p-3"><p className="text-xs font-medium text-slate-200">{user.full_name}</p><p className="mt-1 truncate text-[11px] text-slate-500">{user.email}</p><button onClick={() => void logout()} className="mt-3 text-xs text-slate-400 hover:text-white">Sign out</button></div>
      </aside>
      <section className="min-w-0 flex-1 px-5 py-6 sm:px-8 lg:px-10">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-white/[0.07] pb-5"><div><p className="text-xs font-medium uppercase tracking-[.2em] text-cyan-300">Opportunity intelligence</p><h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">Discover your next move</h1><p className="mt-2 text-sm text-slate-400">Fresh opportunities from configured public sources, organized in one place.</p></div><button onClick={() => void load()} disabled={busy} className="inline-flex items-center gap-2 rounded-lg border border-white/10 bg-white/[0.04] px-3 py-2 text-sm text-slate-200 hover:bg-white/[0.08] disabled:opacity-50"><RefreshCw size={15} className={busy ? "animate-spin" : ""}/> Refresh</button></header>

        <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Metric label="Open opportunities" value={overview?.totals.all} icon={<BriefcaseBusiness size={17}/>} detail="Across all categories"/>
          <Metric label="Technology jobs" value={overview?.totals.technology} icon={<Code2 size={17}/>} detail="Public employer feeds"/>
          <Metric label="Government vacancies" value={overview?.totals.government} icon={<Landmark size={17}/>} detail="Official recruitment sources"/>
          <Metric label="Closing in 14 days" value={overview?.totals.closing_soon} icon={<CalendarClock size={17}/>} detail="Published application deadlines"/>
        </div>

        <section className="mt-6 rounded-2xl border border-cyan-900/40 bg-gradient-to-r from-cyan-950/40 to-slate-900/80 p-5 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-4"><div><div className="flex items-center gap-2 text-sm font-medium text-cyan-200"><Activity size={16}/> Automatic discovery</div><p className="mt-2 text-sm text-slate-300">{overview?.discovery_configured ? "Your configured sources are monitored on the discovery schedule." : "Your discovery engine is ready, but no permitted job sources are enabled yet."}</p><p className="mt-1 text-xs text-slate-500">{sourceStatus}{overview?.last_successful_discovery ? ` · Last successful check ${new Date(overview.last_successful_discovery).toLocaleString()}` : " · No successful discovery recorded yet"}</p></div><span className={overview?.discovery_configured ? "rounded-full border border-emerald-700/50 bg-emerald-950/50 px-3 py-1 text-xs text-emerald-200" : "rounded-full border border-amber-700/50 bg-amber-950/40 px-3 py-1 text-xs text-amber-200"}>{overview?.discovery_configured ? "Monitoring configured" : "Setup required"}</span></div>
          {!overview?.discovery_configured && <p className="mt-4 rounded-lg border border-amber-900/40 bg-amber-950/20 p-3 text-xs leading-5 text-amber-100/80">No vacancies are shown as live until a permitted source is configured and successfully checked. This prevents fabricated or stale job listings.</p>}
        </section>

        <div className="mt-8 flex flex-wrap items-center justify-between gap-3"><div><h2 className="text-lg font-semibold">Opportunity feed</h2><p className="mt-1 text-xs text-slate-500">Browse everything discovered, or narrow the feed when you need to.</p></div><span className="text-xs text-slate-500">{page?.total ?? "—"} records</span></div>
        <div className="mt-4 flex flex-wrap gap-2">{tabs.map((tab) => <button key={tab.id} onClick={() => { setCategory(tab.id as typeof category); setPageNumber(1); }} className={category === tab.id ? "rounded-lg bg-cyan-400 px-4 py-2 text-sm font-semibold text-slate-950" : "rounded-lg border border-white/10 bg-white/[0.03] px-4 py-2 text-sm text-slate-300 hover:bg-white/[0.07]"}>{tab.label}{typeof tab.count === "number" ? ` · ${tab.count}` : ""}</button>)}</div>
        <form onSubmit={(event) => { event.preventDefault(); setPageNumber(1); void load(); }} className="mt-4 grid gap-2 rounded-xl border border-white/[0.08] bg-[#0d1524] p-3 sm:grid-cols-[1fr_220px_auto]"><label className="flex items-center gap-2 rounded-lg border border-white/10 bg-[#080d18] px-3"><Search size={16} className="text-slate-500"/><input aria-label="Optional keyword filter" value={q} onChange={(event) => setQ(event.target.value)} placeholder="Optional keyword or organization" className="min-w-0 flex-1 bg-transparent py-2 text-sm outline-none placeholder:text-slate-600"/></label><label className="flex items-center gap-2 rounded-lg border border-white/10 bg-[#080d18] px-3"><SlidersHorizontal size={15} className="text-slate-500"/><input aria-label="Optional location filter" value={location} onChange={(event) => setLocation(event.target.value)} placeholder="Any location" className="min-w-0 flex-1 bg-transparent py-2 text-sm outline-none placeholder:text-slate-600"/></label><button className="rounded-lg bg-slate-700 px-4 py-2 text-sm font-medium hover:bg-slate-600">Filter feed</button></form>

        {error && <p role="alert" className="mt-4 rounded-lg border border-rose-900 bg-rose-950/30 p-3 text-sm text-rose-200">{error}</p>}
        {busy ? <div className="mt-6 grid gap-3">{[1,2,3].map((item) => <div key={item} className="h-36 animate-pulse rounded-xl border border-white/[0.06] bg-white/[0.025]"/>)}</div> : jobs.length ? <div className="mt-5 grid gap-3">{jobs.map((job) => <JobCard key={job.id} job={job}/>)}</div> : <div className="mt-5 rounded-2xl border border-dashed border-white/15 bg-white/[0.02] px-6 py-12 text-center"><div className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-white/[0.05] text-slate-400"><BriefcaseBusiness size={22}/></div><h3 className="mt-4 font-semibold text-slate-200">{overview?.discovery_configured ? "No matching opportunities yet" : "Your opportunity feed is waiting for sources"}</h3><p className="mx-auto mt-2 max-w-lg text-sm leading-6 text-slate-500">{overview?.discovery_configured ? "The configured sources have not returned open vacancies for these filters. Try clearing filters or check back after the next discovery run." : "An administrator must configure permitted official recruitment feeds and public employer job boards. Once enabled, scheduled discovery will populate this feed automatically."}</p><button onClick={() => { setQ(""); setLocation(""); setCategory("all"); setPageNumber(1); }} className="mt-5 text-sm font-medium text-cyan-300 hover:text-cyan-200">Clear filters</button></div>}
        {page && page.total > page.page_size && <div className="mt-6 flex items-center justify-between border-t border-white/[0.07] pt-4 text-sm text-slate-400"><span>Page {page.page} of {Math.ceil(page.total/page.page_size)}</span><div className="flex gap-2"><button aria-label="Previous page" disabled={pageNumber <= 1} onClick={() => setPageNumber((n) => n-1)} className="rounded-lg border border-white/10 p-2 disabled:opacity-30"><ChevronLeft size={17}/></button><button aria-label="Next page" disabled={pageNumber*page.page_size >= page.total} onClick={() => setPageNumber((n) => n+1)} className="rounded-lg border border-white/10 p-2 disabled:opacity-30"><ChevronRight size={17}/></button></div></div>}
      </section>
    </div>
  </main>;
}

function NavItem({ href, icon, label, active = false }: { href: string; icon: React.ReactNode; label: string; active?: boolean }) {
  return <Link href={href} className={active ? "flex items-center gap-3 rounded-lg bg-cyan-400/10 px-3 py-2.5 text-cyan-200" : "flex items-center gap-3 rounded-lg px-3 py-2.5 text-slate-400 transition hover:bg-white/[0.05] hover:text-white"}>{icon}{label}</Link>;
}
function Metric({ label, value, icon, detail }: { label: string; value?: number; icon: React.ReactNode; detail: string }) {
  return <article className="rounded-xl border border-white/[0.08] bg-[#0d1524] p-4"><div className="flex items-center justify-between text-slate-500"><span className="text-xs">{label}</span>{icon}</div><p className="mt-3 text-2xl font-semibold tabular-nums text-white">{value ?? "—"}</p><p className="mt-1 text-[11px] text-slate-600">{detail}</p></article>;
}
function JobCard({ job }: { job: Job }) {
  const gov = job.category === "government";
  return <article className="rounded-xl border border-white/[0.08] bg-[#0d1524] p-5 transition hover:border-cyan-800/60">
    <div className="flex flex-wrap items-start justify-between gap-3"><div className="min-w-0"><div className="mb-2 flex flex-wrap items-center gap-2"><span className={gov ? "rounded-full bg-emerald-950/60 px-2 py-1 text-[10px] font-medium uppercase tracking-wide text-emerald-300" : "rounded-full bg-cyan-950/60 px-2 py-1 text-[10px] font-medium uppercase tracking-wide text-cyan-300"}>{gov ? "Government" : "Technology"}</span>{job.government_details?.review_required && <span className="text-[10px] text-amber-300">Details need verification</span>}</div><h3 className="text-base font-semibold text-white"><Link href={`/jobs/${job.id}`} className="hover:text-cyan-200">{job.title}</Link></h3><p className="mt-1 text-sm text-slate-400">{job.government_details?.recruiting_body ?? job.organization}{job.location ? ` · ${job.location}` : ""}</p>{job.government_details?.advertisement_number && <p className="mt-2 text-xs text-slate-500">Advertisement {job.government_details.advertisement_number}</p>}</div><div className="text-right text-xs text-slate-500"><p>Deadline</p><p className="mt-1 font-medium text-amber-200">{date(job.application_deadline)}</p></div></div>
    {job.description && <p className="mt-3 line-clamp-2 whitespace-pre-line text-sm leading-6 text-slate-400">{job.description.replace(/<[^>]*>/g, " ").slice(0, 360)}</p>}
    <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.06] pt-3"><span className="text-[11px] text-slate-600">Discovered {date(job.discovered_at)}</span><div className="flex gap-4"><a href={job.source_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-white">Source <ArrowUpRight size={13}/></a>{job.application_url && <a href={job.application_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-medium text-cyan-300">Official application <ArrowUpRight size={13}/></a>}</div></div>
  </article>;
}
