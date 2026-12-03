import React, { useCallback, useEffect, useState } from "react";
import { ArrowRight, Database, FileUp, FolderLock, HardDrive, Network, Plus, Server, Layers } from "lucide-react";
import { AuthUser, OwnerRef, apiFetch, patchDataAsset } from "../api";
import { INTERNAL_DB_LABELS as DB_LABELS } from "../constants";
import { DownloadRawLink, EmptyState, InspectLineageButton, Notice, OriginBadge, OwnerBadge, cx, useOwnerOptions } from "../components/FoundryUI";
import { useStudio } from "../components/StudioContext";

interface InternalLib {
  db_target: string;
  count: number;
}

interface InternalRec {
  record_id: string;
  db_target: string;
  file_id: string;
  version: number;
  owner: string | OwnerRef | null;
  owner_id?: string | null;
  owner_name?: string | null;
  owner_email?: string | null;
  s3_key: string;
  title: string | null;
  fields: Record<string, unknown>;
  status: string;
}

const TEXT_EXTS = new Set(["txt", "md", "json", "csv", "html", "htm"]);

const PIPELINE: Array<{ icon: React.ReactNode; title: string; sub: string }> = [
  { icon: <Layers className="h-4 w-4" />, title: "1 · คลังเอกสาร 8 หมวด", sub: "กฎหมาย มาตรฐาน งานขาย พาร์ทเนอร์ …" },
  { icon: <HardDrive className="h-4 w-4" />, title: "2 · เก็บไฟล์ต้นฉบับ", sub: "ทุกเวอร์ชัน ดาวน์โหลดกลับได้" },
  { icon: <Database className="h-4 w-4" />, title: "3 · ทำดัชนีค้นหา", sub: "ระบบอ่านและแบ่งข้อความให้เอง" },
  { icon: <Network className="h-4 w-4" />, title: "4 · เชื่อมกราฟ", sub: "ขีดความสามารถ · พาร์ทเนอร์" },
];

export const InternalDbPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const { openOwner, dataVersion } = useStudio();
  const [libs, setLibs] = useState<InternalLib[]>([]);
  const [activeDb, setActiveDb] = useState("partners");
  const [records, setRecords] = useState<InternalRec[]>([]);
  const [title, setTitle] = useState("");
  const [filename, setFilename] = useState("TOR-AI-Audit-2570.md");
  const [content, setContent] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ownerVersion, setOwnerVersion] = useState(0);
  const owners = useOwnerOptions(actor, ownerVersion);

  const loadLibs = useCallback(async () => {
    const res = await apiFetch<{ libraries: InternalLib[] }>("/v1/internal", actor);
    setLibs(res.libraries);
  }, [actor]);

  const loadRecords = useCallback(
    async (db: string) => {
      const res = await apiFetch<InternalRec[]>(`/v1/internal/${db}`, actor);
      setRecords(res);
    },
    [actor]
  );

  useEffect(() => {
    void loadLibs().catch(() => undefined);
    void loadRecords(activeDb).catch((e: unknown) => setError(e instanceof Error ? e.message : "โหลดรายการไม่สำเร็จ"));
  }, [activeDb, loadLibs, loadRecords, dataVersion]);

  const handleFilePick = async (file: File | undefined) => {
    if (!file) return;
    setFilename(file.name);
    if (!title.trim()) {
      setTitle(file.name.replace(/\.[^/.]+$/, ""));
    }
    const ext = file.name.split(".").pop()?.toLowerCase() || "";
    if (TEXT_EXTS.has(ext)) {
      const text = await file.text();
      setContent(text.slice(0, 8000));
    } else {
      setContent(`[Binary file uploaded: ${file.name}, size=${file.size} bytes]`);
    }
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    setError(null);
    setNotice(null);
    try {
      await apiFetch(`/v1/internal/${activeDb}/upload`, actor, {
        method: "POST",
        body: JSON.stringify({
          title,
          filename: filename || "entry.md",
          content: content || title,
          fields: { agency_id: "ORG-DE", uploaded_role: actor.role },
        }),
      });
      setNotice(`บันทึกเข้า${DB_LABELS[activeDb] || activeDb} แล้ว`);
      setTitle("");
      setContent("");
      await Promise.all([loadLibs(), loadRecords(activeDb)]);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Internal upload failed");
    }
  };

  const reassign = async (recordId: string, ownerId: string | null) => {
    setError(null);
    try {
      await patchDataAsset(actor, "on_prem", recordId, { owner_id: ownerId });
      setNotice("เปลี่ยนเจ้าของข้อมูลแล้ว");
      setOwnerVersion((v) => v + 1);
      await loadRecords(activeDb);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "เปลี่ยนเจ้าของไม่สำเร็จ");
    }
  };

  const canUpload = actor.role === "admin" || actor.role === "user";

  return (
    <div className="space-y-4" data-testid="internal-db-page">
      <div className="f-card-pad">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <OriginBadge origin="on_prem" />
              <h2 className="text-[18px] font-semibold text-slate-900">คลังข้อมูลภายในองค์กร (On-Premises)</h2>
            </div>
            <p className="f-subtitle mt-0.5">เอกสารและรายการภายใน 8 หมวด (พาร์ทเนอร์ งานก่อนขาย งานหลังขาย ขีดความสามารถ กฎหมาย มาตรฐาน …) · กด “ดูข้อมูลดิบ” เพื่อเปิดเนื้อหาต้นฉบับหรือดาวน์โหลด</p>
          </div>
        </div>
        <div className="mt-3 grid gap-2 md:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr]" data-testid="internal-pipeline-strip">
          {PIPELINE.map((p, i) => (
            <React.Fragment key={p.title}>
              <div className="flex items-center gap-2 rounded-md border border-[#A7D7B9] bg-[#E6F4EA]/60 px-3 py-2 text-[#107C41]">
                {p.icon}
                <div className="leading-tight">
                  <div className="text-[12px] font-semibold">{p.title}</div>
                  <div className="text-[10px] opacity-80">{p.sub}</div>
                </div>
              </div>
              {i < PIPELINE.length - 1 && <ArrowRight className="hidden h-4 w-4 self-center text-slate-300 md:block" />}
            </React.Fragment>
          ))}
        </div>
      </div>

      {notice && <Notice tone="success" onClose={() => setNotice(null)}>{notice}</Notice>}
      {error && <Notice tone="error">{error}</Notice>}

      {/* 8 library tabs */}
      <div className="grid grid-cols-2 gap-2.5 md:grid-cols-4">
        {libs.map((l) => (
          <button
            key={l.db_target}
            type="button"
            data-testid={`internal-lib-${l.db_target}`}
            onClick={() => setActiveDb(l.db_target)}
            className={cx(
              "rounded-lg border p-3 text-left transition",
              activeDb === l.db_target ? "border-[#107C41] bg-[#E6F4EA] text-[#0B5A2F]" : "border-line bg-white hover:bg-[#FAFBFD]"
            )}
          >
            <div className="text-[12px] font-semibold">{DB_LABELS[l.db_target] || l.db_target}</div>
            <div className="mt-1 text-[18px] font-semibold tabular-nums">{l.count} รายการ</div>
          </button>
        ))}
      </div>

      {/* upload form */}
      <div className="f-card-pad">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h3 className="flex items-center gap-2 text-[14px] font-semibold text-slate-900">
            <FolderLock className="h-4 w-4 text-[#107C41]" />
            เพิ่มรายการเองใน {DB_LABELS[activeDb] || activeDb} (ไม่บังคับ)
          </h3>
          <label
            htmlFor="internal-file-picker"
            className={cx(
              "inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#A7D7B9] bg-[#E6F4EA] px-3 py-1.5 text-xs font-medium text-[#107C41] hover:bg-[#d7ecdd]",
              !canUpload && "pointer-events-none opacity-40"
            )}
          >
            <FileUp className="h-3.5 w-3.5" /> เลือกไฟล์จากเครื่อง (.md/.txt/.json/.pdf)
            <input
              id="internal-file-picker"
              type="file"
              data-testid="internal-file-picker"
              className="hidden"
              onChange={(e) => {
                void handleFilePick(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
        </div>

        <form onSubmit={(e) => void handleUpload(e)} className="grid gap-3 md:grid-cols-4">
          <input
            type="text"
            data-testid="internal-title-input"
            placeholder="ชื่อเอกสาร / โครงการ / กฎหมาย"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            disabled={!canUpload}
            className="f-input md:col-span-2"
          />
          <input
            type="text"
            placeholder="ชื่อไฟล์ (เช่น TOR.pdf)"
            value={filename}
            onChange={(e) => setFilename(e.target.value)}
            disabled={!canUpload}
            className="f-input"
          />
          <button
            type="submit"
            disabled={!canUpload}
            data-testid="internal-upload-btn"
            className="inline-flex items-center justify-center gap-1.5 rounded-md bg-[#107C41] px-4 py-1.5 text-[13px] font-semibold text-white hover:bg-[#0B5A2F] disabled:opacity-40"
          >
            <Plus className="h-4 w-4" /> บันทึก
          </button>
          <textarea
            rows={2}
            data-testid="internal-content-input"
            placeholder="รายละเอียด / ขอบเขตงาน / มาตรา..."
            value={content}
            onChange={(e) => setContent(e.target.value)}
            disabled={!canUpload}
            className="f-input md:col-span-4"
          />
        </form>
      </div>

      {/* records */}
      <div className="f-card-pad" data-testid="internal-records-list">
        <h3 className="mb-3 flex items-center gap-2 text-[14px] font-semibold text-slate-900">
          <Server className="h-4 w-4 text-[#107C41]" /> {DB_LABELS[activeDb] || "รายการ"}
        </h3>
        <div className="space-y-2.5">
          {records.length === 0 && <EmptyState>ยังไม่มีรายการในคลังนี้</EmptyState>}
          {records.map((r) => {
            const fields = r.fields || {};
            const lines = ["services", "strengths", "role", "need", "covers", "mandate", "profile", "delivered"]
              .map((key) => fields[key])
              .filter((value) => value !== undefined && value !== null);
            const ownerObj: OwnerRef | null =
              r.owner && typeof r.owner === "object"
                ? r.owner
                : r.owner_id
                  ? { owner_id: r.owner_id, name: r.owner_name || r.owner_id, email: r.owner_email }
                  : null;
            return (
              <div key={r.record_id} className="rounded-md border border-line bg-[#FAFBFD] p-3.5" data-testid={`internal-record-${r.record_id}`}>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <OriginBadge origin="on_prem" compact />
                      <span className="text-[14px] font-semibold text-slate-900">{r.title || r.file_id}</span>
                      <span className="f-pill border-slate-200 bg-[#F0F2F5] text-slate-600">v{r.version}</span>
                    </div>
                    <div className="mt-1 break-all text-[11px] text-slate-500" title={r.s3_key || undefined}>
                      <HardDrive className="mr-1 inline h-3 w-3" />
                      ไฟล์ต้นฉบับ: {(r.s3_key || "").split("/").pop() || "—"}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <InspectLineageButton kind="on_prem" id={r.record_id} label="ดูข้อมูลดิบ" testId={`internal-lineage-${r.record_id}`} />
                    <DownloadRawLink
                      actor={actor}
                      kind="on_prem"
                      id={r.record_id}
                      fileName={(r.s3_key || "").split("/").pop() || null}
                      label="ดาวน์โหลด"
                      className="f-btn-sm"
                      testId={`internal-download-${r.record_id}`}
                    />
                  </div>
                </div>
                <div className="mt-2 space-y-1 text-[13px] text-slate-600" data-testid={`internal-preview-${r.record_id}`}>
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">เนื้อหาตัวอย่างจากต้นฉบับ</div>
                  {lines.length === 0 ? (
                    <p>{String(fields.name || fields.title || "")}</p>
                  ) : (
                    lines.slice(0, 3).map((line) => <p key={String(line)} className="line-clamp-2">{Array.isArray(line) ? line.join(" · ") : String(line)}</p>)
                  )}
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-line pt-2">
                  <span className="text-[11px] text-slate-500">เจ้าของข้อมูล</span>
                  <OwnerBadge owner={ownerObj} canEdit={canUpload} owners={owners} onOpen={openOwner} onReassign={(id) => reassign(r.record_id, id)} />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
