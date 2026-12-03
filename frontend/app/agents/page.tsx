"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useAuth } from "../lib/auth";

type JobOption = { job: { id: string; title: string; organization: string } };
type Approval = { id: string; approval_type: string; status: string; request_summary: string; proposal_data?: Record<string, unknown> | null; decision_notes?: string | null };
type Event = { id: string; node: string; status: string; summary: string; evidence: Record<string, unknown>[] };
type Workflow = {
  id: string; status: string; intent?: string | null; current_node?: string | null; error_code?: string | null;
  output?: Record<string, unknown> | null; events: Event[]; approvals: Approval[];
};
type Page = { items: Omit<Workflow, "output" | "events" | "approvals">[] };

const statusStyles: Record<string, string> = {
  completed: "text-emerald-300", waiting_approval: "text-amber-300", failed: "text-rose-300",
  cancelled: "text-slate-400", running: "text-cyan-300", queued: "text-cyan-300", retrying: "text-amber-300",
};

export default function AgentWorkspace() {
  const { user, loading, authenticatedFetch } = useAuth();
  const router = useRouter();
  const [task, setTask] = useState("");
  const [proposalType, setProposalType] = useState<"none" | "profile" | "resume">("none");
  const [proposalText, setProposalText] = useState("");
  const [jobs, setJobs] = useState<JobOption[]>([]);
  const [jobId, setJobId] = useState("");
  const [history, setHistory] = useState<Page["items"]>([]);
  const [active, setActive] = useState<Workflow | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const loadHistory = useCallback(async () => {
    const [workflowsResponse, matchesResponse] = await Promise.all([
      authenticatedFetch("/api/v1/agent/workflows?page_size=30"),
      authenticatedFetch("/api/v1/matches?page_size=50"),
    ]);
    if (workflowsResponse.ok) setHistory((await workflowsResponse.json() as Page).items);
    if (matchesResponse.ok) setJobs((await matchesResponse.json() as { items: JobOption[] }).items);
  }, [authenticatedFetch]);

  const loadWorkflow = useCallback(async (id: string) => {
    const response = await authenticatedFetch(`/api/v1/agent/workflows/${id}`);
    if (response.ok) setActive(await response.json() as Workflow);
  }, [authenticatedFetch]);

  useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);
  useEffect(() => { if (user) void loadHistory().catch(() => setError("Could not load your workflow history.")); }, [user, loadHistory]);
  useEffect(() => {
    if (!active || !["queued", "running", "retrying"].includes(active.status)) return;
    const timer = window.setInterval(() => { void loadWorkflow(active.id); void loadHistory(); }, 1800);
    return () => window.clearInterval(timer);
  }, [active, loadWorkflow, loadHistory]);

  async function start(event: FormEvent) {
    event.preventDefault();
    setError(""); setBusy(true);
    try {
      let proposal: Record<string, unknown> = {};
      if (proposalType !== "none" && proposalText.trim()) {
        const parsed: unknown = JSON.parse(proposalText);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Proposed changes must be a JSON object.");
        proposal = proposalType === "profile" ? { profile_changes: parsed } : { confirmed_resume_changes: parsed };
      } else if (proposalType !== "none") {
        throw new Error("Enter at least one proposed field before starting this workflow.");
      }
      const response = await authenticatedFetch("/api/v1/agent/workflows", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ task, job_ids: jobId ? [jobId] : [], ...proposal }),
      });
      if (!response.ok) throw new Error((await response.json() as { detail?: string }).detail ?? "Workflow could not be started.");
      const workflow = await response.json() as Workflow;
      setTask(""); setProposalText(""); setProposalType("none"); setActive({ ...workflow, events: [], approvals: [] });
      await loadHistory();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Workflow could not be started."); }
    finally { setBusy(false); }
  }

  async function decide(approval: Approval, decision: "approve" | "reject") {
    if (!active) return;
    setBusy(true); setError("");
    try {
      const response = await authenticatedFetch(`/api/v1/agent/workflows/${active.id}/resume`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approval_id: approval.id, decision }),
      });
      if (!response.ok) throw new Error((await response.json() as { detail?: string }).detail ?? "Approval could not be recorded.");
      await loadWorkflow(active.id); await loadHistory();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Approval could not be recorded."); }
    finally { setBusy(false); }
  }

  async function cancel() {
    if (!active) return;
    const response = await authenticatedFetch(`/api/v1/agent/workflows/${active.id}/cancel`, { method: "POST" });
    if (!response.ok) { setError("This workflow can no longer be cancelled."); return; }
    await loadWorkflow(active.id); await loadHistory();
  }

  if (loading || !user) return <main className="p-10 text-slate-300">Loading your agent workspace…</main>;
  const pendingApproval = active?.approvals.find((approval) => approval.status === "pending");
  const output = active?.output;

  return <main className="min-h-screen px-5 py-8 text-slate-100 md:px-8">
    <div className="mx-auto max-w-6xl">
      <header className="mb-8 flex items-center justify-between border-b border-slate-800 pb-5">
        <div><Link href="/" className="text-sm text-cyan-300">← Dashboard</Link><h1 className="mt-2 text-3xl font-semibold">Agent workspace</h1><p className="mt-2 text-sm text-slate-400">Ask JobPilot to review your profile, confirmed resume, job matches, or eligibility.</p></div>
      </header>
      {error && <p role="alert" className="mb-4 rounded-lg border border-rose-900 bg-rose-950/40 p-3 text-sm text-rose-200">{error}</p>}
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(300px,.8fr)]">
        <section className="space-y-5">
          <form onSubmit={start} className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
            <label htmlFor="agent-task" className="text-sm font-medium">What would you like help with?</label>
            <textarea id="agent-task" value={task} onChange={(event) => setTask(event.target.value)} minLength={3} maxLength={4000} required rows={4} placeholder="For example: Check my eligibility for the selected role and prepare a draft for my review." className="mt-3 w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-sm outline-none focus:border-cyan-600" />
            <label htmlFor="agent-job" className="mt-4 block text-sm font-medium">Job context (optional)</label>
            <select id="agent-job" value={jobId} onChange={(event) => setJobId(event.target.value)} className="mt-2 w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-sm">
              <option value="">Use my general profile and matches</option>
              {jobs.map(({ job }) => <option key={job.id} value={job.id}>{job.title} — {job.organization}</option>)}
            </select>
            <label htmlFor="proposal-type" className="mt-4 block text-sm font-medium">Proposed candidate changes (optional)</label>
            <select id="proposal-type" value={proposalType} onChange={(event) => setProposalType(event.target.value as typeof proposalType)} className="mt-2 w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-sm">
              <option value="none">No change proposal</option><option value="profile">Candidate profile fields</option><option value="resume">Confirmed resume fields</option>
            </select>
            {proposalType !== "none" && <textarea value={proposalText} onChange={(event) => setProposalText(event.target.value)} rows={4} aria-label="Proposed candidate change fields as JSON" placeholder={proposalType === "profile" ? '{"skills":["Python"],"location":"Remote"}' : '{"skills":["Python"],"experience_years":3}'} className="mt-2 w-full rounded-xl border border-slate-700 bg-slate-950 p-3 font-mono text-xs outline-none focus:border-cyan-600" />}
            <button disabled={busy || task.trim().length < 3} className="mt-4 rounded-lg bg-cyan-700 px-4 py-2 text-sm font-semibold disabled:opacity-50">{busy ? "Working…" : "Start workflow"}</button>
          </form>

          {active && <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
            <div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="font-semibold">Current workflow</h2><p className="mt-1 font-mono text-xs text-slate-500">{active.id}</p></div><span className={`text-sm font-medium ${statusStyles[active.status] ?? "text-slate-300"}`}>{active.status.replaceAll("_", " ")}</span></div>
            <p className="mt-3 text-xs text-slate-400">Intent: {active.intent ?? "classifying"} · Current step: {active.current_node ?? "queued"}</p>
            {active.error_code && <p className="mt-3 rounded-lg bg-rose-950/50 p-3 text-sm text-rose-200">Workflow failed ({active.error_code}). You can start another workflow to retry.</p>}
            {active.events.length > 0 && <div className="mt-5"><h3 className="text-sm font-medium">Activity</h3><ol className="mt-3 space-y-3">{active.events.map((item) => <li key={item.id} className="border-l border-cyan-900 pl-3"><div className="text-xs uppercase tracking-wide text-cyan-300">{item.node.replaceAll("_", " ")} · {item.status}</div><p className="mt-1 text-sm text-slate-300">{item.summary}</p>{item.evidence.map((evidence, index) => <p key={index} className="mt-1 text-xs text-slate-500">{String(evidence.title ?? evidence.eligibility_status ?? "Evidence")} {evidence.source_url ? <a className="text-cyan-400 underline" href={String(evidence.source_url)} target="_blank" rel="noreferrer">Source</a> : null}</p>)}</li>)}</ol></div>}
            {pendingApproval && <div className="mt-5 rounded-xl border border-amber-800 bg-amber-950/30 p-4"><h3 className="text-sm font-semibold text-amber-200">Your approval is required</h3><p className="mt-2 text-sm text-slate-300">{pendingApproval.request_summary}</p>{pendingApproval.proposal_data && <pre className="mt-3 max-h-60 overflow-auto whitespace-pre-wrap rounded-lg bg-slate-950 p-3 text-xs text-slate-300">{JSON.stringify(pendingApproval.proposal_data, null, 2)}</pre>}<div className="mt-4 flex gap-2"><button disabled={busy} onClick={() => void decide(pendingApproval, "approve")} className="rounded-lg bg-emerald-800 px-3 py-2 text-sm">Approve</button><button disabled={busy} onClick={() => void decide(pendingApproval, "reject")} className="rounded-lg border border-slate-700 px-3 py-2 text-sm">Reject</button></div></div>}
            {output && <div className="mt-5 rounded-xl border border-slate-800 bg-slate-950 p-4"><h3 className="text-sm font-semibold">Result</h3><p className="mt-2 whitespace-pre-wrap text-sm text-slate-300">{String(output.summary ?? "Workflow finished.")}</p>{Array.isArray(output.action_summaries) && output.action_summaries.map((item, index) => <p key={index} className="mt-2 text-sm text-slate-400">• {String(item)}</p>)}{output.kind === "application_preparation" && <pre className="mt-4 whitespace-pre-wrap rounded-lg bg-slate-900 p-3 text-sm text-slate-300">{String((output.data as Record<string, unknown>)?.draft ?? "")}</pre>}</div>}
            {["queued", "running", "retrying", "waiting_approval"].includes(active.status) && <button onClick={() => void cancel()} className="mt-5 text-xs text-slate-500 underline">Cancel workflow</button>}
          </section>}
        </section>

        <aside className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5"><h2 className="font-semibold">Workflow history</h2><div className="mt-4 space-y-2">{history.length === 0 && <p className="text-sm text-slate-500">No workflows yet.</p>}{history.map((item) => <button key={item.id} onClick={() => void loadWorkflow(item.id)} className="flex w-full items-center justify-between gap-3 rounded-lg bg-slate-950 p-3 text-left hover:bg-slate-800"><span className="min-w-0"><span className="block truncate text-sm">{item.intent ?? "New workflow"}</span><span className="block truncate font-mono text-[10px] text-slate-600">{item.id}</span></span><span className={`shrink-0 text-xs ${statusStyles[item.status] ?? "text-slate-400"}`}>{item.status.replaceAll("_", " ")}</span></button>)}</div></aside>
      </div>
    </div>
  </main>;
}
