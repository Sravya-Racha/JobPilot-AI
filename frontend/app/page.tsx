"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Activity, BriefcaseBusiness, CalendarClock, CheckCircle2, ShieldCheck, Sparkles } from "lucide-react";
import { useAuth } from "./lib/auth";
import NotificationCenter from "./components/NotificationCenter";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
type Health = { status: string; checks: Record<string, string>; llm_provider: string };

export default function Dashboard() {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);
  useEffect(() => {
    fetch(`${API}/api/v1/health`).then((r) => { if (!r.ok) throw new Error("API error"); return r.json(); })
      .then(setHealth).catch(() => setError("Backend is not reachable yet. Start the services with Docker Compose."));
  }, []);
  const cards = [
    { label: "Government opportunities", icon: ShieldCheck, note: "Official-feed discovery", href: "/jobs?category=government" },
    { label: "Technology jobs", icon: BriefcaseBusiness, note: "Public ATS feeds", href: "/jobs?category=technology" },
    { label: "Recommended matches", icon: Sparkles, note: "Eligibility and fit are evaluated separately", href: "/matches" },
    { label: "Applications", icon: CalendarClock, note: "Review drafts and track application status", href: "/applications" },
    { label: "Agent workspace", icon: Sparkles, note: "Run explainable workflows with approval controls", href: "/agents" },
    { label: "Eligibility checks", icon: CheckCircle2, note: "Evidence-based engine upcoming" },
    { label: "Application timeline", icon: CalendarClock, note: "Follow deadlines and status history", href: "/applications" },
  ];
  if (loading || !user) return <main className="flex min-h-screen items-center justify-center text-sm text-slate-400">Loading your dashboard…</main>;

  return <main className="min-h-screen"><div className="mx-auto max-w-7xl px-6 py-8">
    <header className="flex flex-col gap-4 border-b border-slate-800 pb-8 md:flex-row md:items-center md:justify-between">
      <div><div className="mb-2 flex items-center gap-2 text-sm text-cyan-300"><Sparkles size={16}/> JOB INTELLIGENCE PLATFORM</div><h1 className="text-3xl font-semibold tracking-tight text-white">JobPilot AI</h1><p className="mt-2 text-slate-400">Discover opportunities. Verify eligibility. Prepare applications.</p></div>
      <div className="flex items-center gap-3"><span className="text-sm text-slate-300">{user.full_name}</span><NotificationCenter/><Link href="/profile" className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:bg-slate-800">Profile</Link><Link href="/resumes" className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:bg-slate-800">Resumes</Link><Link href="/applications" className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:bg-slate-800">Applications</Link><button onClick={() => void logout()} className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:bg-slate-800">Log out</button></div>
      <div className="rounded-xl border border-slate-800 bg-slate-900 px-4 py-3 text-sm"><div className="flex items-center gap-2 text-slate-300"><Activity size={16}/> System status</div><div className="mt-1 font-medium">{health?.status ?? (error ? "Disconnected" : "Checking…")}</div>{error && <p className="mt-1 max-w-xs text-xs text-amber-300">{error}</p>}</div>
    </header>
    <section className="mt-8 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{cards.map(({ label, icon: Icon, note, href }) => <article key={label} className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5"><div className="flex items-center justify-between text-sm text-slate-400"><span>{label}</span><Icon size={18}/></div><div className="mt-5 text-3xl font-semibold text-white">—</div><p className="mt-2 text-xs text-slate-500">{note}</p>{href && <Link href={href} className="mt-4 inline-block text-sm text-cyan-300">Browse jobs →</Link>}</article>)}</section>
    <section className="mt-8 grid gap-5 lg:grid-cols-2"><article className="rounded-2xl border border-emerald-900/60 bg-slate-900/60 p-6"><h2 className="text-lg font-semibold text-white">Government recruitment intelligence</h2><p className="mt-2 text-sm leading-6 text-slate-400">Official recruitment feed records, application deadlines and source-backed notice details.</p><Link href="/jobs?category=government" className="mt-5 inline-flex rounded-full border border-emerald-800 px-3 py-1 text-xs text-emerald-200">Browse government jobs</Link></article><article className="rounded-2xl border border-cyan-900/60 bg-slate-900/60 p-6"><h2 className="text-lg font-semibold text-white">Technology job intelligence</h2><p className="mt-2 text-sm leading-6 text-slate-400">Company career opportunities from configured public ATS feeds and APIs.</p><Link href="/jobs?category=technology" className="mt-5 inline-flex rounded-full border border-cyan-800 px-3 py-1 text-xs text-cyan-200">Browse technology jobs</Link></article></section>
    <section className="mt-8 rounded-2xl border border-slate-800 bg-slate-900/60 p-6"><h2 className="font-semibold text-white">Service checks</h2><div className="mt-4 grid gap-3 sm:grid-cols-3">{["database", "redis", "ollama"].map((name) => <div key={name} className="rounded-xl bg-slate-950 p-4"><div className="text-sm capitalize text-slate-400">{name}</div><div className="mt-1 text-sm font-medium text-white">{health?.checks?.[name] ?? "Not checked"}</div></div>)}</div><p className="mt-4 text-xs text-slate-500">Dashboard metrics will be populated from persisted API data; no sample job counts are fabricated.</p></section>
  </div></main>;
}
