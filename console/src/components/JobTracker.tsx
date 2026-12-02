import React, { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { AuthUser, apiFetch, jobStateBadgeClass } from "../api";

interface JobRow {
  job_id: string;
  raw_id: string | null;
  source_id: string;
  channel: string;
  step: number;
  state: string;
  counts: { in: number; dedup: number; out: number };
  error: string | null;
}

type Verdict = "running" | "done" | "duplicate" | "failed" | "filtered";

const MAX_WAIT_MS = 120_000;
// A job that stays at "tagged" is one Step 3 filtered out (pass=false): it never continues to Step 4+.
const FILTER_GRACE_MS = 30_000;
const LAST_STEP = 7;

const STEP_LABELS: Record<number, string> = {
  1: "รับเข้าคิว",
  2: "อ่านและเก็บต้นฉบับ",
  3: "กำกับคำสำคัญ",
  4: "สร้างกราฟ",
  5: "เทียบกฎหมาย",
  6: "ค้นหาสัญญาณ",
  7: "นำเข้า Ontology",
};

function verdictOf(job: JobRow, taggedForMs: number): Verdict {
  if (job.state === "duplicate") return "duplicate";
  if (job.state === "fail") return "failed";
  if (job.state === "stored" && job.step >= LAST_STEP) return "done";
  if (job.state === "tagged" && taggedForMs > FILTER_GRACE_MS) return "filtered";
  return "running";
}

function describe(job: JobRow, verdict: Verdict): string {
  switch (verdict) {
    case "duplicate":
      return "ข้อมูลนี้เคยเข้าแล้ว ระบบไม่สร้างซ้ำ (idempotent)";
    case "failed":
      return job.error ? "ไม่สำเร็จ: " + job.error : "ไม่สำเร็จ";
    case "done":
      return "ผ่านครบ Step 1–7 ถึงปลายทางแล้ว ย้อนกลับถึงต้นฉบับได้";
    case "filtered":
      return "จบที่ Step 3: ไม่ผ่านเกณฑ์คำสำคัญ (ต้นฉบับยังเก็บใน raw ย้อนดูได้ แต่ไม่ถูกส่งต่อ)";
    default:
      return "เสร็จขั้น: " + (STEP_LABELS[job.step] ?? "Step " + job.step) + " — กำลังไปขั้นถัดไป";
  }
}

/** Polls one job and shows where it is on Steps 1-7 until it is done, duplicate, failed, or filtered out. */
export const JobTracker: React.FC<{ actor: AuthUser; jobId: string; label: string; onDone?: () => void }> = ({
  actor,
  jobId,
  label,
  onDone,
}) => {
  const [job, setJob] = useState<JobRow | null>(null);
  const [verdict, setVerdict] = useState<Verdict>("running");
  const [timedOut, setTimedOut] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const started = Date.now();
    let taggedSince: number | null = null;
    let timer: number | undefined;

    const poll = async () => {
      try {
        const row = await apiFetch<JobRow>(`/v1/jobs/${jobId}`, actor);
        if (cancelled) return;
        taggedSince = row.state === "tagged" ? (taggedSince ?? Date.now()) : null;
        const next = verdictOf(row, taggedSince ? Date.now() - taggedSince : 0);
        setJob(row);
        setVerdict(next);
        if (next !== "running") {
          onDone?.();
          return;
        }
      } catch {
        // transient error: keep polling until the deadline
      }
      if (Date.now() - started > MAX_WAIT_MS) {
        if (!cancelled) setTimedOut(true);
        return;
      }
      timer = window.setTimeout(() => void poll(), 1500);
    };

    void poll();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [jobId, actor, onDone]);

  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs" data-testid={`job-tracker-${jobId}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-slate-800">{label}</span>
        <span className="font-mono text-slate-500">{jobId}</span>
        {job && <span className={`rounded-full px-2 py-0.5 font-medium ${jobStateBadgeClass(job.state)}`}>{job.state}</span>}
        {verdict === "running" && !timedOut && <Loader2 className="h-3.5 w-3.5 animate-spin text-slate-400" />}
      </div>
      <div className="mt-1.5 text-slate-600" data-testid="job-tracker-text" data-verdict={verdict}>
        {job ? describe(job, verdict) : "กำลังตรวจสถานะ…"}
        {timedOut && " (รอนานกว่า 2 นาที ดูต่อที่หน้า สถานะงาน)"}
      </div>
      {job && (
        <div className="mt-1 font-mono text-[11px] text-slate-500">
          channel={job.channel} · step={job.step} · in={job.counts?.in ?? 0} dedup={job.counts?.dedup ?? 0} out={job.counts?.out ?? 0}
          {job.raw_id ? ` · ${job.raw_id}` : ""}
        </div>
      )}
    </div>
  );
};
