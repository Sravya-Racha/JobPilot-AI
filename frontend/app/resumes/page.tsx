"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, Download, FileText, LoaderCircle, Trash2, Upload } from "lucide-react";

import { useAuth } from "../lib/auth";

type ResumeItem = {
  id: string;
  original_filename: string;
  file_format: "pdf" | "docx";
  file_size: number;
  processing_status: "pending" | "processing" | "completed" | "failed";
  uploaded_at: string;
};
type ExtractedValue = { value: string | null; status: string; confidence: number; evidence: string | null };
type ParsedData = {
  processing_status: "completed" | "failed";
  error_message: string | null;
  confirmed_data: Record<string, unknown> | null;
  extracted_text: string | null;
  structured_data: {
    full_name: ExtractedValue;
    email: ExtractedValue;
    phone: ExtractedValue;
    location: ExtractedValue;
    professional_summary: ExtractedValue;
    programming_languages: { value: string; confidence: number; evidence: string }[];
    frameworks_and_tools: { value: string; confidence: number; evidence: string }[];
    education: {
      degree: ExtractedValue;
      university: ExtractedValue;
      branch: ExtractedValue;
      graduation_year: ExtractedValue;
      grade: ExtractedValue;
    }[];
    work_experience: { value: string }[];
    internships: { value: string }[];
    projects: { value: string }[];
    certifications: { value: string }[];
    achievements: { value: string }[];
  } | null;
};
type Editable = { full_name: string; summary: string; university: string; degree: string; branch: string; graduation_year: string; cgpa: string };

function formatSize(bytes: number) {
  return bytes < 1024 * 1024 ? `${(bytes / 1024).toFixed(0)} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function displayField(field: ExtractedValue | undefined) {
  if (!field) return "Not found in this resume";
  if (field.status === "not_provided") return "Marked as not provided in this resume";
  return field.value ?? "Not found in this resume";
}

export default function ResumesPage() {
  const { user, loading, logout, authenticatedFetch, uploadResume } = useAuth();
  const router = useRouter();
  const [resumes, setResumes] = useState<ResumeItem[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [parsed, setParsed] = useState<ParsedData | null>(null);
  const [editing, setEditing] = useState<Editable | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);

  const loadResumes = useCallback(async () => {
    const response = await authenticatedFetch("/api/v1/resumes");
    if (!response.ok) throw new Error("Could not load your resumes.");
    setResumes(await response.json() as ResumeItem[]);
  }, [authenticatedFetch]);

  useEffect(() => {
    if (!user) return;
    let live = true;
    const load = async () => {
      try {
        const response = await authenticatedFetch("/api/v1/resumes");
        if (response.ok && live) setResumes(await response.json() as ResumeItem[]);
      } catch { if (live) setError("Resume service is unavailable."); }
    };
    void load();
    const timer = window.setInterval(() => { void load(); }, 2500);
    return () => { live = false; window.clearInterval(timer); };
  }, [user, authenticatedFetch]);

  async function handleUpload(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError(""); setNotice(""); setProgress(0);
    try {
      await uploadResume(file, setProgress);
      setNotice("Resume uploaded. Parsing is running in the background.");
      await loadResumes();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Resume upload failed.");
    } finally {
      window.setTimeout(() => setProgress(null), 1200);
    }
  }

  async function showParsedData(resumeId: string) {
    setSelectedId(resumeId); setParsed(null); setEditing(null); setError(""); setNotice("");
    const response = await authenticatedFetch(`/api/v1/resumes/${resumeId}/parsed-data`);
    if (!response.ok) {
      const body = await response.json().catch(() => null) as { detail?: string } | null;
      setError(body?.detail ?? "Parsed information is not available yet.");
      return;
    }
    const data = await response.json() as ParsedData;
    setParsed(data);
    if (data.structured_data) {
      const firstEducation = data.structured_data.education[0];
      setEditing({
        full_name: data.structured_data.full_name.value ?? user?.full_name ?? "",
        summary: data.structured_data.professional_summary.value ?? "",
        university: firstEducation?.university.value ?? "",
        degree: firstEducation?.degree.value ?? "",
        branch: firstEducation?.branch.value ?? "",
        graduation_year: firstEducation?.graduation_year.value ?? "",
        cgpa: firstEducation?.grade.value ?? "",
      });
    }
  }

  async function downloadResume(resume: ResumeItem) {
    setError("");
    const response = await authenticatedFetch(`/api/v1/resumes/${resume.id}/download`);
    if (!response.ok) { setError("The resume file could not be downloaded."); return; }
    const url = URL.createObjectURL(await response.blob());
    const anchor = document.createElement("a");
    anchor.href = url; anchor.download = resume.original_filename; anchor.click();
    URL.revokeObjectURL(url);
  }

  async function deleteResume(resume: ResumeItem) {
    if (!window.confirm(`Delete ${resume.original_filename}?`)) return;
    setError("");
    const response = await authenticatedFetch(`/api/v1/resumes/${resume.id}`, { method: "DELETE" });
    if (!response.ok) { setError("The resume could not be deleted."); return; }
    setResumes((items) => items.filter((item) => item.id !== resume.id));
    if (selectedId === resume.id) { setSelectedId(null); setParsed(null); setEditing(null); }
  }

  async function saveToProfile() {
    if (!editing || !editing.full_name.trim()) { setError("A full name is required before updating your profile."); return; }
    setBusy(true); setError(""); setNotice("");
    try {
      const listResponse = await authenticatedFetch("/api/v1/profiles");
      if (!listResponse.ok) throw new Error("Could not load your candidate profile.");
      const profiles = await listResponse.json() as { id: string; skills: string[] | null; projects: string[] | null; internships: string[] | null; work_experience: string[] | null; certifications: string[] | null; preferred_job_types: string[] | null; preferred_locations: string[] | null; salary_expectation_min: number | null; salary_expectation_max: number | null; experience_years: number | null; date_of_birth: string | null; nationality: string | null; category: string | null; location: string | null }[];
      const payload = {
        ...(profiles[0] ?? {}),
        full_name: editing.full_name,
        summary: editing.summary || null,
        university: editing.university || null,
        degree: editing.degree || null,
        branch: editing.branch || null,
        graduation_year: /^\d{4}$/.test(editing.graduation_year) ? Number(editing.graduation_year) : null,
        cgpa: editing.cgpa && !editing.cgpa.includes("%") ? editing.cgpa : null,
      };
      const profile = profiles[0];
      const response = await authenticatedFetch(
        profile ? `/api/v1/profiles/${profile.id}` : "/api/v1/profiles",
        { method: profile ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) },
      );
      if (!response.ok) {
        const body = await response.json().catch(() => null) as { detail?: string } | null;
        throw new Error(body?.detail ?? "Could not update your candidate profile.");
      }
      setNotice("Candidate profile updated with the edited resume information.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not update the candidate profile.");
    } finally { setBusy(false); }
  }

  async function confirmForMatching() {
    if (!selectedId || !parsed?.structured_data || !editing) return;
    setBusy(true); setError(""); setNotice("");
    const structured = parsed.structured_data;
    const payload = {
      skills: [...new Set([...structured.programming_languages, ...structured.frameworks_and_tools].map((item) => item.value))],
      education: [{ degree: editing.degree || null, branch: editing.branch || null, university: editing.university || null, graduation_year: /^\d{4}$/.test(editing.graduation_year) ? Number(editing.graduation_year) : null, cgpa: editing.cgpa && !editing.cgpa.includes("%") ? editing.cgpa : null }],
      projects: structured.projects.map((item) => item.value), internships: structured.internships.map((item) => item.value),
      work_experience: structured.work_experience.map((item) => item.value), certifications: structured.certifications.map((item) => item.value),
      ...(structured.location.value ? { location: structured.location.value } : {}),
      ...(structured.professional_summary.value ? { professional_summary: editing.summary || structured.professional_summary.value } : {}),
    };
    try {
      const response = await authenticatedFetch(`/api/v1/resumes/${selectedId}/parsed-data/confirm`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      if (!response.ok) { const body = await response.json().catch(() => null) as { detail?: string } | null; throw new Error(body?.detail ?? "Resume information could not be confirmed."); }
      setParsed({ ...parsed, confirmed_data: payload });
      setNotice("Reviewed resume information is confirmed for matching. Candidate profile values remain authoritative.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Resume information could not be confirmed."); }
    finally { setBusy(false); }
  }

  if (loading || !user) return <main className="flex min-h-screen items-center justify-center text-sm text-slate-400">Loading your resumes…</main>;

  return <main className="min-h-screen"><div className="mx-auto max-w-6xl px-6 py-8">
    <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-6">
      <div><Link href="/" className="inline-flex items-center gap-2 text-sm text-cyan-300"><ArrowLeft size={16}/> Dashboard</Link><h1 className="mt-3 text-3xl font-semibold text-white">Resume management</h1><p className="mt-2 text-sm text-slate-400">Upload private resume versions and review locally extracted information.</p></div>
      <button onClick={() => void logout()} className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:bg-slate-800">Log out</button>
    </header>

    <section className="mt-7 rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
      <div className="flex flex-wrap items-center justify-between gap-4"><div><h2 className="font-semibold text-white">Upload a resume</h2><p className="mt-1 text-sm text-slate-400">PDF or DOCX, up to the configured upload limit.</p></div>
        <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg bg-cyan-400 px-4 py-2.5 font-semibold text-slate-950"><Upload size={17}/> Choose file<input className="sr-only" type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" onChange={handleUpload}/></label></div>
      {progress !== null && <div className="mt-4" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress}><div className="h-2 overflow-hidden rounded bg-slate-800"><div className="h-full bg-cyan-400 transition-all" style={{ width: `${progress}%` }}/></div><p className="mt-1 text-right text-xs text-slate-400">{progress}%</p></div>}
      {error && <p role="alert" className="mt-4 text-sm text-rose-300">{error}</p>}
      {notice && <p role="status" className="mt-4 text-sm text-emerald-300">{notice}</p>}
    </section>

    <div className="mt-7 grid gap-6 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
      <section><div className="mb-3 flex items-center justify-between"><h2 className="font-semibold text-white">Your resume versions</h2><span className="text-xs text-slate-500">{resumes.length} files</span></div>
        {resumes.length === 0 ? <div className="rounded-xl border border-dashed border-slate-700 p-8 text-center text-sm text-slate-500">Uploaded resumes will appear here.</div> : <div className="space-y-3">{resumes.map((resume) => <article key={resume.id} className={`rounded-xl border p-4 ${selectedId === resume.id ? "border-cyan-500/60 bg-slate-900" : "border-slate-800 bg-slate-900/50"}`}>
          <div className="flex items-start gap-3"><FileText className="mt-1 shrink-0 text-cyan-300" size={18}/><div className="min-w-0 flex-1"><h3 className="truncate text-sm font-medium text-white">{resume.original_filename}</h3><p className="mt-1 text-xs text-slate-500">{resume.file_format.toUpperCase()} · {formatSize(resume.file_size)} · {new Date(resume.uploaded_at).toLocaleDateString()}</p><p className="mt-2 inline-flex items-center gap-1.5 text-xs capitalize text-slate-300">{resume.processing_status === "processing" && <LoaderCircle size={13} className="animate-spin"/>}{resume.processing_status === "completed" ? "Parsed" : resume.processing_status}</p></div></div>
          <div className="mt-3 flex gap-2"><button onClick={() => void showParsedData(resume.id)} disabled={resume.processing_status === "pending" || resume.processing_status === "processing"} className="rounded-md border border-slate-700 px-2.5 py-1.5 text-xs text-slate-200 disabled:opacity-40">Review extracted data</button><button aria-label={`Download ${resume.original_filename}`} onClick={() => void downloadResume(resume)} className="rounded-md border border-slate-700 p-1.5 text-slate-300"><Download size={15}/></button><button aria-label={`Delete ${resume.original_filename}`} onClick={() => void deleteResume(resume)} className="rounded-md border border-slate-700 p-1.5 text-rose-300"><Trash2 size={15}/></button></div>
        </article>)}</div>}
      </section>

      <section><h2 className="mb-3 font-semibold text-white">Extracted information</h2>
        {!parsed && <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-6 text-sm text-slate-500">Choose a completed resume version to review its extraction.</div>}
        {parsed?.processing_status === "failed" && <div className="rounded-xl border border-amber-800/60 bg-amber-950/20 p-5"><h3 className="font-medium text-amber-200">Parsing needs attention</h3><p className="mt-2 text-sm text-amber-100/80">{parsed.error_message ?? "The document could not be parsed."}</p></div>}
        {parsed?.processing_status === "completed" && parsed.structured_data && editing && <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/60 p-5">
          <p className="text-xs leading-5 text-slate-500">Review and edit these evidence-backed suggestions. Values not found in the resume are left blank.</p>
          <div className="grid gap-3 sm:grid-cols-2">{([["full_name", "Full name"], ["university", "University"], ["degree", "Degree"], ["branch", "Branch"], ["graduation_year", "Graduation year"], ["cgpa", "CGPA / grade"]] as const).map(([key, label]) => <label key={key} className="text-xs text-slate-400">{label}<input value={editing[key]} onChange={(event) => setEditing({ ...editing, [key]: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" /></label>)}</div>
          <label className="block text-xs text-slate-400">Professional summary<textarea rows={4} value={editing.summary} onChange={(event) => setEditing({ ...editing, summary: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" /></label>
          <div className="grid gap-3 sm:grid-cols-2"><p className="text-sm text-slate-300">Email: {displayField(parsed.structured_data.email)}</p><p className="text-sm text-slate-300">Phone: {displayField(parsed.structured_data.phone)}</p><p className="text-sm text-slate-300">Location: {displayField(parsed.structured_data.location)}</p><p className="text-sm text-slate-300">Languages: {parsed.structured_data.programming_languages.map((item) => item.value).join(", ") || "Not found"}</p><p className="text-sm text-slate-300 sm:col-span-2">Frameworks and tools: {parsed.structured_data.frameworks_and_tools.map((item) => item.value).join(", ") || "Not found"}</p></div>
          {parsed.structured_data.education.length > 0 && <div><h3 className="text-sm font-medium text-white">Education evidence</h3>{parsed.structured_data.education.map((education, index) => <p key={index} className="mt-1 text-xs leading-5 text-slate-400">{education.degree.evidence ?? education.university.evidence ?? ""}</p>)}</div>}
          {parsed.structured_data.work_experience.length > 0 && <EvidenceList title="Work experience" values={parsed.structured_data.work_experience.map((item) => item.value)}/>}
          {parsed.structured_data.internships.length > 0 && <EvidenceList title="Internships" values={parsed.structured_data.internships.map((item) => item.value)}/>}
          {parsed.structured_data.projects.length > 0 && <EvidenceList title="Projects" values={parsed.structured_data.projects.map((item) => item.value)}/>}
          {parsed.structured_data.certifications.length > 0 && <EvidenceList title="Certifications" values={parsed.structured_data.certifications.map((item) => item.value)}/>}
          {parsed.structured_data.achievements.length > 0 && <EvidenceList title="Achievements" values={parsed.structured_data.achievements.map((item) => item.value)}/>}
          <button disabled={busy} onClick={() => void saveToProfile()} className="rounded-lg bg-cyan-400 px-4 py-2 text-sm font-semibold text-slate-950 disabled:opacity-50">{busy ? "Saving…" : "Save edited information to profile"}</button>
          <button disabled={busy} onClick={() => void confirmForMatching()} className="ml-2 rounded-lg border border-emerald-700 px-4 py-2 text-sm font-semibold text-emerald-200 disabled:opacity-50">{busy ? "Saving…" : parsed.confirmed_data ? "Update confirmed matching data" : "Confirm reviewed fields for matching"}</button>
          {parsed.confirmed_data && <p className="text-xs text-emerald-300">Candidate-confirmed data is available to the matching engine.</p>}
        </div>}
      </section>
    </div>
  </div></main>;
}

function EvidenceList({ title, values }: { title: string; values: string[] }) {
  return <div><h3 className="text-sm font-medium text-white">{title}</h3><ul className="mt-1 list-disc space-y-1 pl-5 text-xs leading-5 text-slate-400">{values.map((value, index) => <li key={`${index}-${value}`}>{value}</li>)}</ul></div>;
}
