import React, { useEffect, useState } from "react";
import { Download, FileText, GitMerge, History, ListChecks, RefreshCw } from "lucide-react";
import { AuthUser, OwnerRef, apiFetch, getStoredSession, patchDataAsset } from "../api";
import {
  EmptyState,
  InspectLineageButton,
  OriginBadge,
  OwnerBadge,
  PageHeader,
  SourceLinkPill,
  StatusPill,
  cx,
  toneForStatus,
  useOwnerOptions,
} from "../components/FoundryUI";
import { useStudio } from "../components/StudioContext";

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
  canonical_url?: string | null;
  data_origin?: string | null;
  owner_id?: string | null;
  owner_name?: string | null;
  owner_email?: string | null;
  owner?: OwnerRef | null;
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

const ownerOf = (r: RawRecord): OwnerRef | null =>
  r.owner ?? (r.owner_id ? { owner_id: r.owner_id, name: r.owner_name || r.owner_id, email: r.owner_email } : null);

export const JobsPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const { openOwner, openLineage, dataVersion } = useStudio();
  const [tab, setTab] = useState<"jobs" | "records" | "audit">("jobs");
  const [jobs, setJobs] = useState<JobRow[]>([]);
  const [records, setRecords] = useState<RawRecord[]>([]);
  const [audit, setAudit] = useState<AuditRow[]>([]);
  const [selectedDetail, setSelectedDetail] = useState<RecordDetail | null>(null);
  const [stateFilter, setStateFilter] = useState("");
  const [ownerVersion, setOwnerVersion] = useState(0);
  const owners = useOwnerOptions(actor, ownerVersion);
  const canEdit = actor.role !== "viewer";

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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stateFilter, dataVersion]);

  const openRecord = async (rawId: string) => {
    const detail = await apiFetch<RecordDetail>(`/v1/records/${rawId}`, actor);
    setSelectedDetail(detail);
  };

  const reassign = async (rawId: string, ownerId: string | null) => {
    await patchDataAsset(actor, "online", rawId, { owner_id: ownerId });
    setOwnerVersion((v) => v + 1);
    await load();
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

  const tabBtn = (id: "jobs" | "records" | "audit", testId: string, icon: React.ReactNode, label: string) => (
    <button type="button" onClick={() => setTab(id)} data-testid={testId} className={cx("f-tab", tab === id && "f-tab-active")}>
      {icon} {label}
    </button>
  );

  return (
    <div className="space-y-4">
      <PageHeader
        icon={<ListChecks className="h-5 w-5" />}
        title="สถานะงาน · คลังข้อมูลดิบ · Audit Log"
        subtitle="ตรวจสอบ job_runs, raw_records (รวมเวอร์ชัน supersedes_id / cites_raw_id) และบันทึกการใช้งานย้อนหลัง"
        actions={
          <button type="button" onClick={() => void load()} className="f-btn">
            <RefreshCw className="h-3.5 w-3.5" /> รีเฟรช
          </button>
        }
      />

      <div className="flex gap-1 border-b border-line">
        {tabBtn("jobs", "tab-jobs", <ListChecks className="h-4 w-4" />, `สถานะงาน (${jobs.length})`)}
        {tabBtn("records", "tab-records", <FileText className="h-4 w-4" />, `คลังข้อมูลดิบ (${records.length})`)}
        {tabBtn("audit", "tab-audit", <History className="h-4 w-4" />, `Audit Log (${audit.length})`)}
      </div>

      {tab === "jobs" && (
        <div className="f-card overflow-hidden">
          <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
            <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">กรองสถานะ</span>
            {["", "queued", "parsing", "tagged", "stored", "duplicate", "fail"].map((st) => (
              <button
                key={st || "all"}
                type="button"
                onClick={() => setStateFilter(st)}
                className={cx(
                  "f-pill cursor-pointer",
                  stateFilter === st ? "border-[#0F6CBD] bg-[#0F6CBD] text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                )}
              >
                {st || "ทั้งหมด"}
              </button>
            ))}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead>
                <tr>
                  <th className="f-th">Job ID</th>
                  <th className="f-th">Source</th>
                  <th className="f-th">Channel</th>
                  <th className="f-th">Raw ID</th>
                  <th className="f-th">Step</th>
                  <th className="f-th">State</th>
                  <th className="f-th">Error</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {jobs.map((j) => (
                  <tr key={j.job_id} className="hover:bg-[#FAFBFD]">
                    <td className="f-td font-mono text-[12px]">{j.job_id}</td>
                    <td className="f-td">{j.source_id}</td>
                    <td className="f-td text-slate-600">{j.channel}</td>
                    <td className="f-td font-mono text-[12px]">
                      {j.raw_id ? (
                        <button
                          type="button"
                          onClick={() => {
                            setTab("records");
                            void openRecord(j.raw_id!);
                          }}
                          className="text-[#0F6CBD] underline"
                        >
                          {j.raw_id}
                        </button>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="f-td text-slate-600">Step {j.step}</td>
                    <td className="f-td"><StatusPill tone={toneForStatus(j.state)}>{j.state}</StatusPill></td>
                    <td className="f-td text-[#C50F1F]">{j.error || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {jobs.length === 0 && <div className="p-4"><EmptyState>ยังไม่มีงาน</EmptyState></div>}
          </div>
        </div>
      )}

      {tab === "records" && (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="f-card overflow-hidden lg:col-span-2">
            <div className="max-h-[75vh] divide-y divide-slate-100 overflow-y-auto">
              {records.map((r) => {
                const selected = selectedDetail?.record.raw_id === r.raw_id;
                return (
                  <div
                    key={r.raw_id}
                    role="button"
                    tabIndex={0}
                    onClick={() => void openRecord(r.raw_id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        void openRecord(r.raw_id);
                      }
                    }}
                    data-testid={`raw-record-${r.raw_id}`}
                    className={cx("w-full cursor-pointer px-4 py-3 text-left transition", selected ? "bg-[#EBF3FC]/60" : "hover:bg-[#FAFBFD]")}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono text-xs font-bold text-slate-800">{r.raw_id}</span>
                        <OriginBadge origin={r.data_origin || "online"} compact />
                        <span className="f-pill border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]">{r.bucket}</span>
                        <span className="f-pill border-slate-200 bg-[#F0F2F5] text-slate-600">v{r.doc_version}</span>
                        {r.supersedes_id && <span className="f-pill border-[#DDD6FE] bg-[#F3EFFE] text-[#6B21A8]">supersedes {r.supersedes_id}</span>}
                        {r.cites_raw_id && <span className="f-pill border-[#F5DE9A] bg-[#FFF4CE] text-[#8A5100]">cites {r.cites_raw_id}</span>}
                        {r.is_counter_evidence && <span className="f-pill border-[#F4B6BB] bg-[#FDE7E9] text-[#C50F1F]">counter-evidence</span>}
                      </div>
                      <span className="text-xs text-slate-400">{r.lang?.toUpperCase()}</span>
                    </div>
                    <div className="mt-1.5 font-medium text-slate-900">{r.title || r.raw_id}</div>
                    <div className="mt-1 line-clamp-2 text-xs text-slate-600">{r.text_normalized}</div>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <SourceLinkPill url={r.canonical_url} fileName={r.canonical_url ? null : r.files?.[0]?.split("/").pop()} minioKey={r.files?.[0]} />
                      <OwnerBadge owner={ownerOf(r)} canEdit={canEdit} owners={owners} onOpen={openOwner} onReassign={(id) => reassign(r.raw_id, id)} />
                      <button type="button" className="f-btn f-btn-sm" onClick={(e) => { e.stopPropagation(); openLineage("online", r.raw_id); }}>
                        <GitMerge className="h-3 w-3" /> ดู Lineage เต็ม
                      </button>
                    </div>
                  </div>
                );
              })}
              {records.length === 0 && <div className="p-4"><EmptyState>ยังไม่มีบันทึกดิบ</EmptyState></div>}
            </div>
          </div>

          <div className="f-card-pad" data-testid="record-detail-drawer">
            <h3 className="mb-3 text-[13px] font-semibold text-slate-900">รายละเอียด Raw Record & Chunks</h3>
            {selectedDetail ? (
              <div className="space-y-3 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <div className="font-mono font-bold text-[#0F6CBD]">{selectedDetail.record.raw_id}</div>
                  <InspectLineageButton kind="online" id={selectedDetail.record.raw_id} label="ดู Lineage เต็ม" />
                </div>
                <div className="text-slate-700">
                  <strong>Title:</strong> {selectedDetail.record.title}
                </div>
                {selectedDetail.record.canonical_url && (
                  <div>
                    <SourceLinkPill url={selectedDetail.record.canonical_url} max={48} />
                  </div>
                )}
                <div className="grid grid-cols-2 gap-2 rounded-md bg-[#F5F6F8] p-2.5 text-slate-600">
                  <div>Published: {selectedDetail.record.published_at || "—"}</div>
                  <div>Event Date: {selectedDetail.record.event_date || "—"}</div>
                  <div>Origin Key: {selectedDetail.record.origin_key || "—"}</div>
                  <div>Version: v{selectedDetail.record.doc_version}</div>
                </div>
                <div>
                  <strong className="text-slate-700">Files (MinIO):</strong>
                  <ul className="mt-1 space-y-1 font-mono text-[11px] text-slate-600">
                    {selectedDetail.record.files.map((f) => (
                      <li key={f} className="rounded bg-[#F0F2F5] px-2 py-1">{f}</li>
                    ))}
                  </ul>
                </div>
                <div>
                  <strong className="text-slate-700">Chunks ({selectedDetail.chunks.length}) · Offset-Verified:</strong>
                  <div className="mt-1.5 max-h-64 space-y-2 overflow-y-auto">
                    {selectedDetail.chunks.map((c) => (
                      <div key={c.chunk_id} className="rounded border border-line bg-[#FAFBFD] p-2">
                        <div className="mb-1 font-mono text-[10px] text-slate-500">#{c.ord} · page {c.page} · [{c.start_off}:{c.end_off}]</div>
                        <div className="text-slate-800">{c.text}</div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <p className="py-12 text-center text-xs text-slate-400">คลิกที่รายการทางซ้ายเพื่อดูข้อความที่ normalize แล้วและ chunks</p>
            )}
          </div>
        </div>
      )}

      {tab === "audit" && (
        <div className="f-card overflow-hidden">
          {actor.role === "admin" && (
            <div className="flex items-center justify-end gap-2 border-b border-line px-4 py-2.5">
              <button type="button" data-testid="export-audit-csv" onClick={() => void handleExportAudit("csv")} className="f-btn f-btn-sm">
                <Download className="h-3.5 w-3.5" /> ส่งออก CSV
              </button>
              <button type="button" data-testid="export-audit-json" onClick={() => void handleExportAudit("json")} className="f-btn f-btn-sm">
                <Download className="h-3.5 w-3.5" /> ส่งออก JSON
              </button>
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead>
                <tr>
                  <th className="f-th">ID</th>
                  <th className="f-th">Actor</th>
                  <th className="f-th">Role</th>
                  <th className="f-th">Action</th>
                  <th className="f-th">Target</th>
                  <th className="f-th">Before → After</th>
                  <th className="f-th">At</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {audit.map((a) => (
                  <tr key={a.event_id} className="hover:bg-[#FAFBFD]">
                    <td className="f-td font-mono text-slate-500">#{a.event_id}</td>
                    <td className="f-td font-medium text-slate-900">{a.actor}</td>
                    <td className="f-td"><span className="rounded bg-[#F0F2F5] px-2 py-0.5 text-slate-700">{a.role}</span></td>
                    <td className="f-td font-mono text-[#0F6CBD]">{a.action}</td>
                    <td className="f-td font-mono text-slate-700">{a.target}</td>
                    <td className="f-td font-mono text-[11px] text-slate-600">
                      {a.before_state ? JSON.stringify(a.before_state) : "—"} → {a.after_state ? JSON.stringify(a.after_state) : "—"}
                    </td>
                    <td className="f-td text-slate-500">{new Date(a.at).toLocaleString()}</td>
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
