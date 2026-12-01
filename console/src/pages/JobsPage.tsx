import React, { useEffect, useState } from "react";
import { Download, FileText, History, ListChecks, RefreshCw } from "lucide-react";
import { AuthUser, apiFetch, getStoredSession, jobStateBadgeClass } from "../api";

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

interface RawRecord {
  raw_id: string;
  source_id: string;
  type: string;
  bucket: string;
  lang: string | null;
  origin_key: string | null;
  doc_version: number;
  supersedes_id: string | null;
  cites_raw_id: string | null;
  title: string | null;
  published_at: string | null;
  event_date: string | null;
  text_normalized: string;
  files: string[];
  is_counter_evidence: boolean;
}

interface AuditRow {
  event_id: number;
  actor: string;
  role: string;
  action: string;
  target: string;
  before_state: Record<string, unknown> | null;
  after_state: Record<string, unknown> | null;
  at: string;
}

interface RecordDetail {
  record: RawRecord;
  chunks: Array<{ chunk_id: number; ord: number; page: number; start_off: number; end_off: number; text: string }>;
}

export const JobsPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [tab, setTab] = useState<"jobs" | "records" | "audit">("jobs");
  const [jobs, setJobs] = useState<JobRow[]>([]);
  const [records, setRecords] = useState<RawRecord[]>([]);
  const [audit, setAudit] = useState<AuditRow[]>([]);
  const [selectedDetail, setSelectedDetail] = useState<RecordDetail | null>(null);
  const [stateFilter, setStateFilter] = useState("");

  const load = async () => {
    const q = stateFilter ? `?state=${encodeURIComponent(stateFilter)}` : "";
    const [j, r, a] = await Promise.all([
      apiFetch<JobRow[]>(`/v1/jobs${q}`, actor),
      apiFetch<RawRecord[]>("/v1/records", actor),
      apiFetch<AuditRow[]>("/v1/audit", actor),
    ]);
    setJobs(j);
    setRecords(r);
    setAudit(a);
  };

  useEffect(() => {
    void load();
  }, [stateFilter]);

  const openRecord = async (rawId: string) => {
    const detail = await apiFetch<RecordDetail>(`/v1/records/${rawId}`, actor);
    setSelectedDetail(detail);
  };

  const handleExportAudit = async (fmt: "csv" | "json") => {
    const session = getStoredSession();
    const headers: Record<string, string> = {};
    if (session?.token) headers.Authorization = `Bearer ${session.token}`;
    const resp = await fetch(`/api/v1/audit/export?format=${fmt}`, { headers });
    if (!resp.ok) return;
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `n2b-audit-log.${fmt}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">สถานะงาน · คลังข้อมูลดิบ · Audit Log</h2>
          <p className="text-sm text-slate-500">
            ตรวจสอบ job_runs, raw_records (รวมเวอร์ชัน supersedes_id / cites_raw_id) และบันทึกการใช้งานย้อนหลัง
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-4 w-4" /> รีเฟรช
        </button>
      </div>

      <div className="flex gap-2 border-b border-slate-200 pb-2">
        <button
          type="button"
          onClick={() => setTab("jobs")}
          data-testid="tab-jobs"
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            tab === "jobs" ? "bg-blue-600 text-white" : "text-slate-600 hover:bg-slate-100"
          }`}
        >
          <ListChecks className="h-4 w-4" /> สถานะงาน ({jobs.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("records")}
          data-testid="tab-records"
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            tab === "records" ? "bg-blue-600 text-white" : "text-slate-600 hover:bg-slate-100"
          }`}
        >
          <FileText className="h-4 w-4" /> คลังข้อมูลดิบ ({records.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("audit")}
          data-testid="tab-audit"
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            tab === "audit" ? "bg-blue-600 text-white" : "text-slate-600 hover:bg-slate-100"
          }`}
        >
          <History className="h-4 w-4" /> Audit Log ({audit.length})
        </button>
      </div>

      {tab === "jobs" && (
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <span className="text-xs font-medium text-slate-500">กรองสถานะ:</span>
            {["", "queued", "parsing", "tagged", "stored", "duplicate", "fail"].map((st) => (
              <button
                key={st || "all"}
                type="button"
                onClick={() => setStateFilter(st)}
                className={`rounded-full px-3 py-1 text-xs font-medium ${
                  stateFilter === st ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                }`}
              >
                {st || "ทั้งหมด"}
              </button>
            ))}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 pr-3">Job ID</th>
                  <th className="py-2 pr-3">Source</th>
                  <th className="py-2 pr-3">Channel</th>
                  <th className="py-2 pr-3">Raw ID</th>
                  <th className="py-2 pr-3">Step</th>
                  <th className="py-2 pr-3">State</th>
                  <th className="py-2">Error</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {jobs.map((j) => (
                  <tr key={j.job_id}>
                    <td className="py-2.5 pr-3 font-mono text-slate-800">{j.job_id}</td>
                    <td className="py-2.5 pr-3 text-slate-700">{j.source_id}</td>
                    <td className="py-2.5 pr-3 text-slate-600">{j.channel}</td>
                    <td className="py-2.5 pr-3 font-mono text-blue-700">
                      {j.raw_id ? (
                        <button
                          type="button"
                          onClick={() => {
                            setTab("records");
                            void openRecord(j.raw_id!);
                          }}
                          className="underline"
                        >
                          {j.raw_id}
                        </button>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="py-2.5 pr-3 text-slate-600">Step {j.step}</td>
                    <td className="py-2.5 pr-3">
                      <span className={`rounded-full px-2.5 py-0.5 font-medium ${jobStateBadgeClass(j.state)}`}>
                        {j.state}
                      </span>
                    </td>
                    <td className="py-2.5 text-rose-600">{j.error || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "records" && (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm lg:col-span-2">
            <div className="space-y-2.5">
              {records.map((r) => (
                <button
                  key={r.raw_id}
                  type="button"
                  onClick={() => void openRecord(r.raw_id)}
                  data-testid={`raw-record-${r.raw_id}`}
                  className={`w-full rounded-xl border p-3.5 text-left transition ${
                    selectedDetail?.record.raw_id === r.raw_id
                      ? "border-blue-500 bg-blue-50/40"
                      : "border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs font-bold text-slate-800">{r.raw_id}</span>
                      <span className="rounded bg-blue-50 px-2 py-0.5 text-xs font-medium text-blue-700">{r.bucket}</span>
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700">v{r.doc_version}</span>
                      {r.supersedes_id && (
                        <span className="rounded bg-purple-100 px-2 py-0.5 text-xs font-medium text-purple-800">
                          supersedes {r.supersedes_id}
                        </span>
                      )}
                      {r.cites_raw_id && (
                        <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
                          cites {r.cites_raw_id}
                        </span>
                      )}
                      {r.is_counter_evidence && (
                        <span className="rounded bg-rose-100 px-2 py-0.5 text-xs font-medium text-rose-800">
                          counter-evidence
                        </span>
                      )}
                    </div>
                    <span className="text-xs text-slate-400">{r.lang?.toUpperCase()}</span>
                  </div>
                  <div className="mt-1.5 font-medium text-slate-900">{r.title || r.raw_id}</div>
                  <div className="mt-1 line-clamp-2 text-xs text-slate-600">{r.text_normalized}</div>
                </button>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm" data-testid="record-detail-drawer">
            <h3 className="mb-3 text-sm font-semibold text-slate-900">รายละเอียด Raw Record & Chunks</h3>
            {selectedDetail ? (
              <div className="space-y-3 text-xs">
                <div className="font-mono font-bold text-blue-700">{selectedDetail.record.raw_id}</div>
                <div className="text-slate-700">
                  <strong>Title:</strong> {selectedDetail.record.title}
                </div>
                <div className="grid grid-cols-2 gap-2 rounded bg-slate-50 p-2.5 text-slate-600">
                  <div>Published: {selectedDetail.record.published_at || "—"}</div>
                  <div>Event Date: {selectedDetail.record.event_date || "—"}</div>
                  <div>Origin Key: {selectedDetail.record.origin_key || "—"}</div>
                  <div>Version: v{selectedDetail.record.doc_version}</div>
                </div>
                <div>
                  <strong className="text-slate-700">Files (MinIO):</strong>
                  <ul className="mt-1 space-y-1 font-mono text-[11px] text-slate-600">
                    {selectedDetail.record.files.map((f) => (
                      <li key={f} className="rounded bg-slate-100 px-2 py-1">
                        {f}
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <strong className="text-slate-700">Chunks ({selectedDetail.chunks.length}) · Offset-Verified:</strong>
                  <div className="mt-1.5 max-h-64 space-y-2 overflow-y-auto">
                    {selectedDetail.chunks.map((c) => (
                      <div key={c.chunk_id} className="rounded border border-slate-200 bg-slate-50 p-2">
                        <div className="mb-1 font-mono text-[10px] text-slate-500">
                          #{c.ord} · page {c.page} · [{c.start_off}:{c.end_off}]
                        </div>
                        <div className="text-slate-800">{c.text}</div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <p className="py-12 text-center text-xs text-slate-400">
                คลิกที่รายการทางซ้ายเพื่อดูข้อความที่ normalize แล้วและ chunks
              </p>
            )}
          </div>
        </div>
      )}

      {tab === "audit" && (
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          {actor.role === "admin" && (
            <div className="mb-4 flex items-center justify-end gap-2">
              <button
                type="button"
                data-testid="export-audit-csv"
                onClick={() => void handleExportAudit("csv")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Download className="h-3.5 w-3.5" /> ส่งออก CSV
              </button>
              <button
                type="button"
                data-testid="export-audit-json"
                onClick={() => void handleExportAudit("json")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Download className="h-3.5 w-3.5" /> ส่งออก JSON
              </button>
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 pr-3">ID</th>
                  <th className="py-2 pr-3">Actor</th>
                  <th className="py-2 pr-3">Role</th>
                  <th className="py-2 pr-3">Action</th>
                  <th className="py-2 pr-3">Target</th>
                  <th className="py-2 pr-3">Before → After</th>
                  <th className="py-2">At</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {audit.map((a) => (
                  <tr key={a.event_id}>
                    <td className="py-2 pr-3 font-mono text-slate-500">#{a.event_id}</td>
                    <td className="py-2 pr-3 font-medium text-slate-900">{a.actor}</td>
                    <td className="py-2 pr-3">
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-700">{a.role}</span>
                    </td>
                    <td className="py-2 pr-3 font-mono text-blue-700">{a.action}</td>
                    <td className="py-2 pr-3 font-mono text-slate-700">{a.target}</td>
                    <td className="py-2 pr-3 font-mono text-[11px] text-slate-600">
                      {a.before_state ? JSON.stringify(a.before_state) : "—"} →{" "}
                      {a.after_state ? JSON.stringify(a.after_state) : "—"}
                    </td>
                    <td className="py-2 text-slate-500">{new Date(a.at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
