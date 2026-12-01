"use client";

import { useEffect, useState } from "react";
import { Activity, BriefcaseBusiness, CalendarClock, CheckCircle2, ShieldCheck, Sparkles } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
type Health = { status: string; checks: Record<string, string>; llm_provider: string };

export default function Dashboard() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    fetch(`${API}/api/v1/health`).then((r) => { if (!r.ok) throw new Error("API error"); return r.json(); })
      .then(setHealth).catch(() => setError("Backend is not reachable yet. Start the services with Docker Compose."));
  }, []);
  const cards = [
    { label: "Government opportunities", icon: ShieldCheck, note: "Discovery module upcoming" },
    { label: "Technology jobs", icon: BriefcaseBusiness, note: "Discovery module upcoming" },
    { label: "Eligibility checks", icon: CheckCircle2, note: "Evidence-based engine upcoming" },
    { label: "Upcoming deadlines", icon: CalendarClock, note: "Deadline monitor upcoming" }
  ];
  return <main className="min-h-screen"><div className="mx-auto max-w-7xl px-6 py-8">
    <header className="flex flex-col gap-4 border-b border-slate-800 pb-8 md:flex-row md:items-center md:justify-between">
      <div><div className="mb-2 flex items-center gap-2 text-sm text-cyan-300"><Sparkles size={16}/> JOB INTELLIGENCE PLATFORM</div><h1 className="text-3xl font-semibold tracking-tight text-white">JobPilot AI</h1><p className="mt-2 text-slate-400">Discover opportunities. Verify eligibility. Prepare applications.</p></div>
      <div className="rounded-xl border border-slate-800 bg-slate-900 px-4 py-3 text-sm"><div className="flex items-center gap-2 text-slate-300"><Activity size={16}/> System status</div><div className="mt-1 font-medium">{health?.status ?? (error ? "Disconnected" : "Checking…")}</div>{error && <p className="mt-1 max-w-xs text-xs text-amber-300">{error}</p>}</div>
    </header>
    <section className="mt-8 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{cards.map(({label,icon:Icon,note}) => <article key={label} className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5"><div className="flex items-center justify-between text-sm text-slate-400"><span>{label}</span><Icon size={18}/></div><div className="mt-5 text-3xl font-semibold text-white">—</div><p className="mt-2 text-xs text-slate-500">{note}</p></article>)}</section>
    <section className="mt-8 grid gap-5 lg:grid-cols-2"><article className="rounded-2xl border border-slate-800 bg-slate-900/60 p-6"><h2 className="text-lg font-semibold text-white">Government recruitment intelligence</h2><p className="mt-2 text-sm leading-6 text-slate-400">Recruitment notices, official PDF extraction, vacancy analysis and evidence-backed eligibility checks.</p><div className="mt-5 inline-flex rounded-full border border-slate-700 px-3 py-1 text-xs text-slate-300">Planned module</div></article><article className="rounded-2xl border border-slate-800 bg-slate-900/60 p-6"><h2 className="text-lg font-semibold text-white">Technology job intelligence</h2><p className="mt-2 text-sm leading-6 text-slate-400">Company career monitoring, job description extraction, skill matching and opportunity ranking.</p><div className="mt-5 inline-flex rounded-full border border-slate-700 px-3 py-1 text-xs text-slate-300">Planned module</div></article></section>
    <section className="mt-8 rounded-2xl border border-slate-800 bg-slate-900/60 p-6"><h2 className="font-semibold text-white">Service checks</h2><div className="mt-4 grid gap-3 sm:grid-cols-3">{["database","redis","ollama"].map((name) => <div key={name} className="rounded-xl bg-slate-950 p-4"><div className="text-sm capitalize text-slate-400">{name}</div><div className="mt-1 text-sm font-medium text-white">{health?.checks?.[name] ?? "Not checked"}</div></div>)}</div><p className="mt-4 text-xs text-slate-500">Dashboard metrics will be populated from persisted API data; no sample job counts are fabricated.</p></section>
  </div></main>;
}
