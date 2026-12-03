"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Activity, ArrowRight, Bell, BriefcaseBusiness, CalendarClock, Code2, Landmark, LayoutDashboard, LogOut, ShieldCheck, Sparkles, UserRound, FileText, RefreshCw } from "lucide-react";
import { useAuth } from "./lib/auth";
import NotificationCenter from "./components/NotificationCenter";

type Health = { status: string; checks: Record<string, string>; llm_provider: string };
type Job = { id: string; title: string; organization: string; category: string; location: string | null; application_deadline: string | null; source_url: string; application_url: string | null };
type Overview = { totals: { all: number; technology: number; government: number; closing_soon: number }; sources: { total: number; enabled: number; failed: number }; last_successful_discovery: string | null; recent_jobs: Job[]; discovery_configured: boolean };

export default function Dashboard() {
  const { user, loading, logout, authenticatedFetch } = useAuth();
  const router = useRouter();
  const [health, setHealth] = useState<Health | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const load = useCallback(async () => {
    setBusy(true); setError("");
    try {
      const [healthResponse, overviewResponse] = await Promise.all([
        fetch("http://localhost:8000/api/v1/health/ready"),
        authenticatedFetch("/api/v1/jobs/discovery/overview"),
      ]);
      if (healthResponse.ok) setHealth(await healthResponse.json() as Health);
      if (!overviewResponse.ok) throw new Error("Could not load your opportunity overview.");
      setOverview(await overviewResponse.json() as Overview);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Dashboard data is temporarily unavailable."); }
    finally { setBusy(false); }
  }, [authenticatedFetch]);
  useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);
  useEffect(() => { if (user) void load(); }, [user, load]);
  if (loading || !user) return <main className="flex min-h-screen items-center justify-center bg-[#080d18] text-sm text-slate-400">Loading JobPilot…</main>;

  const stats = [
    { label: "Open opportunities", value: overview?.totals.all, icon: <BriefcaseBusiness size={18}/>, note: "Across both categories" },
    { label: "Technology jobs", value: overview?.totals.technology, icon: <Code2 size={18}/>, note: "Employer career feeds" },
    { label: "Government vacancies", value: overview?.totals.government, icon: <Landmark size={18}/>, note: "Recruitment notices" },
    { label: "Closing soon", value: overview?.totals.closing_soon, icon: <CalendarClock size={18}/>, note: "Next 14 days" },
  ];
  return <main className="min-h-screen bg-[#080d18] text-slate-100"><div className="mx-auto flex min-h-screen max-w-[1500px]">
    <aside className="hidden w-64 shrink-0 border-r border-white/[0.07] bg-[#0b1220] px-5 py-7 lg:flex lg:flex-col">
      <Link href="/" className="flex items-center gap-3"><span className="grid h-10 w-10 place-items-center rounded-xl bg-cyan-400 text-slate-950"><Sparkles size={21}/></span><span><b className="block">JobPilot AI</b><small className="text-slate-500">Career intelligence</small></span></Link>
      <p className="mb-3 mt-10 px-3 text-[10px] font-semibold uppercase tracking-[.2em] text-slate-600">Workspace</p><nav className="space-y-1 text-sm">
        <SideLink href="/" active icon={<LayoutDashboard size={17}/>} label="Dashboard"/>
        <SideLink href="/jobs" icon={<BriefcaseBusiness size={17}/>} label="All opportunities"/>
        <SideLink href="/jobs?category=government" icon={<Landmark size={17}/>} label="Government jobs"/>
        <SideLink href="/jobs?category=technology" icon={<Code2 size={17}/>} label="Technology jobs"/>
        <SideLink href="/matches" icon={<Sparkles size={17}/>} label="Recommended for me"/>
        <SideLink href="/applications" icon={<CalendarClock size={17}/>} label="My applications"/>
      </nav>
      <p className="mb-3 mt-9 px-3 text-[10px] font-semibold uppercase tracking-[.2em] text-slate-600">My workspace</p><nav className="space-y-1 text-sm">
        <SideLink href="/profile" icon={<UserRound size={17}/>} label="Profile & eligibility"/>
        <SideLink href="/resumes" icon={<FileText size={17}/>} label="Resume manager"/>
        <SideLink href="/agents" icon={<Activity size={17}/>} label="AI agent workspace"/>
        <SideLink href="/notifications" icon={<Bell size={17}/>} label="Notifications"/>
      </nav>
      <div className="mt-auto rounded-xl border border-white/[0.08] bg-white/[0.03] p-3"><p className="text-xs font-medium">{user.full_name}</p><p className="mt-1 truncate text-[11px] text-slate-500">{user.email}</p><button onClick={() => void logout()} className="mt-3 inline-flex items-center gap-2 text-xs text-slate-400 hover:text-white"><LogOut size={13}/> Sign out</button></div>
    </aside>
    <section className="min-w-0 flex-1 px-5 py-7 sm:px-8 lg:px-10">
      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-white/[0.07] pb-6"><div><p className="text-xs font-semibold uppercase tracking-[.2em] text-cyan-300">Your career command center</p><h1 className="mt-2 text-3xl font-semibold tracking-tight">Good to see you, {user.full_name.split(" ")[0]}</h1><p className="mt-2 text-sm text-slate-400">Your opportunities, eligibility and applications — all in one place.</p></div><div className="flex items-center gap-2"><NotificationCenter/><button onClick={() => void load()} disabled={busy} className="inline-flex items-center gap-2 rounded-lg border border-white/10 px-3 py-2 text-sm text-slate-300 hover:bg-white/[0.06]"><RefreshCw size={15} className={busy ? "animate-spin" : ""}/> Refresh</button></div></header>
      <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{stats.map((stat) => <article key={stat.label} className="rounded-xl border border-white/[0.08] bg-[#0d1524] p-4"><div className="flex items-center justify-between text-slate-500"><span className="text-xs">{stat.label}</span>{stat.icon}</div><p className="mt-3 text-2xl font-semibold tabular-nums">{stat.value ?? "—"}</p><p className="mt-1 text-[11px] text-slate-600">{stat.note}</p></article>)}</div>
      <section className="mt-6 rounded-2xl border border-cyan-900/40 bg-gradient-to-r from-cyan-950/40 to-slate-900/80 p-5 sm:p-6"><div className="flex flex-wrap items-start justify-between gap-4"><div><div className="flex items-center gap-2 text-sm font-semibold text-cyan-200"><Activity size={17}/> Discovery engine</div><p className="mt-2 text-sm text-slate-300">{overview?.discovery_configured ? "Configured public sources are checked automatically on their schedule." : "Your workspace is ready. Permitted public job sources still need to be configured before vacancies can flow in."}</p><p className="mt-1 text-xs text-slate-500">{overview?.sources.enabled ?? 0} active sources · {overview?.sources.failed ?? 0} sources reporting errors · API {health?.status ?? "checking"}</p></div><span className={overview?.discovery_configured ? "rounded-full border border-emerald-700/50 bg-emerald-950/50 px-3 py-1 text-xs text-emerald-200" : "rounded-full border border-amber-700/50 bg-amber-950/40 px-3 py-1 text-xs text-amber-200"}>{overview?.discovery_configured ? "Monitoring configured" : "Source setup required"}</span></div>{!overview?.discovery_configured && <p className="mt-4 text-xs leading-5 text-amber-100/80">No sample counts or fabricated job cards are displayed. Add and verify permitted sources to begin automatic discovery.</p>}</section>
      <div className="mt-8 flex items-end justify-between gap-3"><div><h2 className="text-lg font-semibold">Recently discovered</h2><p className="mt-1 text-xs text-slate-500">The latest open opportunities recorded by the discovery engine.</p></div><Link href="/jobs" className="inline-flex items-center gap-1 text-sm text-cyan-300 hover:text-cyan-200">View all <ArrowRight size={15}/></Link></div>
      {error && <p role="alert" className="mt-4 rounded-lg border border-rose-900 bg-rose-950/30 p-3 text-sm text-rose-200">{error}</p>}
      {overview?.recent_jobs?.length ? <div className="mt-4 grid gap-3 md:grid-cols-2">{overview.recent_jobs.slice(0,6).map((job) => <article key={job.id} className="rounded-xl border border-white/[0.08] bg-[#0d1524] p-4"><span className="text-[10px] uppercase tracking-wider text-cyan-300">{job.category}</span><h3 className="mt-2 font-semibold"><Link href={`/jobs/${job.id}`} className="hover:text-cyan-200">{job.title}</Link></h3><p className="mt-1 text-xs text-slate-400">{job.organization}{job.location ? ` · ${job.location}` : ""}</p></article>)}</div> : <div className="mt-4 rounded-xl border border-dashed border-white/15 p-8 text-center"><p className="text-sm font-medium text-slate-300">{busy ? "Loading recent opportunities…" : "No discovered opportunities yet"}</p><p className="mt-2 text-xs text-slate-500">Once sources are configured and scheduled discovery succeeds, new vacancies will appear here automatically.</p><Link href="/jobs" className="mt-4 inline-flex items-center gap-2 text-sm text-cyan-300">Explore opportunity feed <ArrowRight size={14}/></Link></div>}
      <div className="mt-8 grid gap-3 sm:grid-cols-2"><QuickCard href="/matches" title="Your recommendations" note="Evidence-based eligibility and explainable match scores." icon={<ShieldCheck size={19}/>} /><QuickCard href="/applications" title="Application tracker" note="Keep drafts, approvals, deadlines and status history together." icon={<CalendarClock size={19}/>} /></div>
    </section>
  </div></main>;
}
function SideLink({ href, icon, label, active = false }: { href: string; icon: React.ReactNode; label: string; active?: boolean }) { return <Link href={href} className={active ? "flex items-center gap-3 rounded-lg bg-cyan-400/10 px-3 py-2.5 text-cyan-200" : "flex items-center gap-3 rounded-lg px-3 py-2.5 text-slate-400 transition hover:bg-white/[0.05] hover:text-white"}>{icon}{label}</Link>; }
function QuickCard({ href, title, note, icon }: { href: string; title: string; note: string; icon: React.ReactNode }) { return <Link href={href} className="flex items-start gap-3 rounded-xl border border-white/[0.08] bg-[#0d1524] p-4 hover:border-cyan-900/60"><span className="rounded-lg bg-white/[0.05] p-2 text-cyan-300">{icon}</span><span><b className="text-sm">{title}</b><span className="mt-1 block text-xs leading-5 text-slate-500">{note}</span></span></Link>; }
