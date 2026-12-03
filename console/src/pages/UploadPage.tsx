import React, { useEffect, useState } from "react";
import { ExternalLink, FileUp, Globe, Send, UploadCloud } from "lucide-react";
import { AuthUser, apiFetch, jobStateBadgeClass, sha256Hex } from "../api";
import { Notice, OriginBadge, PageHeader, useOwnerOptions } from "../components/FoundryUI";
import { PRESET_NEWS_URLS } from "../constants";

interface UploadItemStatus {
  id: string;
  filename: string;
  size: number;
  payloadId?: string;
  jobId?: string;
  state: "uploading" | "queued" | "parsing" | "tagged" | "stored" | "duplicate" | "fail";
  error?: string;
}

const TOPIC_LABELS: Record<string, string> = {
  policy: "นโยบาย",
  news: "ข่าว",
  trend: "เทรนด์",
  agenda: "วาระ",
  budget: "งบประมาณ",
  technology: "เทคโนโลยี",
  market: "ตลาด",
  domain: "โดเมนงาน",
  agency: "หน่วยงาน",
  laws: "กฎหมาย",
  presales: "ก่อนขาย",
  postsales: "หลังขาย",
  capability: "ความสามารถ",
  partners: "พาร์ทเนอร์",
};

const STATE_LABELS: Record<string, string> = {
  uploading: "กำลังส่ง",
  queued: "รับแล้ว",
  parsing: "กำลังอ่าน",
  tagged: "จัดหมวดแล้ว",
  stored: "พร้อมใช้",
  duplicate: "มีอยู่แล้ว",
  fail: "ไม่สำเร็จ",
};

let uploadItemSeq = 0;

export const UploadPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [docType, setDocType] = useState("report");
  const [bucket, setBucket] = useState("technology");
  const [sourceId, setSourceId] = useState("SRC-UPLOAD-01");
  const [title, setTitle] = useState("");
  const [ownerId, setOwnerId] = useState("");
  const owners = useOwnerOptions(actor);
  const [items, setItems] = useState<UploadItemStatus[]>([]);
  const [error, setError] = useState<string | null>(null);

  // LINE Webhook Simulator
  const [lineGroup, setLineGroup] = useState("Cybercrime-HR");
  const [lineText, setLineText] = useState("");
  const [lineNotice, setLineNotice] = useState<string | null>(null);

  // Manual Step 1 Channel Ingest (News / Agency / Law / URL list)
  const [manualType, setManualType] = useState("news");
  const [manualBucket, setManualBucket] = useState("policy");
  const [manualTitle, setManualTitle] = useState("");
  const [manualUrl, setManualUrl] = useState("");
  const [manualBody, setManualBody] = useState("");
  const [manualNotice, setManualNotice] = useState<string | null>(null);

  const updateItem = (id: string, patch: Partial<UploadItemStatus>) => {
    setItems((prev) => prev.map((it) => (it.id === id ? { ...it, ...patch } : it)));
  };

  useEffect(() => {
    const active = items.filter((i) => i.jobId && ["queued", "parsing", "tagged"].includes(i.state));
    if (active.length === 0) return;

    const timer = setInterval(() => {
      void Promise.all(
        active.map(async (item) => {
          try {
            const job = await apiFetch<{ state: UploadItemStatus["state"]; error?: string }>(
              `/v1/jobs/${item.jobId}`,
              actor
            );
            updateItem(item.id, { state: job.state, error: job.error });
          } catch {
            // keep polling
          }
        })
      );
    }, 800);
    return () => clearInterval(timer);
  }, [items, actor]);

  const uploadSingleFile = async (file: File) => {
    uploadItemSeq += 1;
    const tempId = `${file.name}-${uploadItemSeq}`;
    setItems((prev) => [{ id: tempId, filename: file.name, size: file.size, state: "uploading" }, ...prev]);

    try {
      const digest = await sha256Hex(file);
      const contentType = file.type || "application/octet-stream";
      const req = await apiFetch<{
        payload_id: string;
        proxy_upload_path?: string;
        duplicate: boolean;
      }>("/v1/uploads", actor, {
        method: "POST",
        body: JSON.stringify({
          filename: file.name,
          type: docType,
          bucket,
          source_id: sourceId,
          size: file.size || 1,
          content_type: contentType,
          title: title || file.name,
          ...(ownerId ? { owner_id: ownerId } : {}),
          ...(digest ? { sha256: digest } : {}),
        }),
      });

      if (req.duplicate) {
        updateItem(tempId, { payloadId: req.payload_id, state: "duplicate" });
        return;
      }

      if (!req.proxy_upload_path) {
        throw new Error("Missing presigned proxy upload path");
      }

      const putResp = await fetch(req.proxy_upload_path, {
        method: "PUT",
        headers: { "Content-Type": contentType },
        body: file,
      });
      if (!putResp.ok) {
        throw new Error(`MinIO upload failed (${putResp.status})`);
      }

      const commit = await apiFetch<{ payload_id: string; job_id: string; state: "queued" }>(
        `/v1/uploads/${req.payload_id}/commit`,
        actor,
        { method: "POST" }
      );
      updateItem(tempId, { payloadId: commit.payload_id, jobId: commit.job_id, state: "queued" });
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : "Upload error";
      updateItem(tempId, { state: "fail", error: msg });
      setError(msg);
    }
  };

  const handleFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    setError(null);
    // one after another, in the order picked: if the same file is chosen twice, the first one is the original
    for (const file of Array.from(fileList)) {
      await uploadSingleFile(file);
    }
  };

  const handleLineWebhook = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!lineText.trim()) return;
    setError(null);
    setLineNotice(null);
    try {
      const res = await apiFetch<{ payload_id: string; job_id: string }>("/v1/webhooks/line", actor, {
        method: "POST",
        body: JSON.stringify({
          group: lineGroup,
          sender: actor.display_name,
          text: lineText,
        }),
      });
        setLineNotice("รับข้อความจากกลุ่มแล้ว");
      setLineText("");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "LINE webhook failed");
    }
  };

  const handleManualIngest = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!manualBody.trim() && !manualUrl.trim()) return;
    setError(null);
    setManualNotice(null);
    const sourceByType: Record<string, string> = {
      news: "SRC-AI",
      agency: "SRC-GOV",
      law: "SRC-LAW",
      report: "SRC-UPLOAD-01",
    };
    const chosenSource = sourceByType[manualType] || "SRC-UPLOAD-01";
    try {
      if (manualBody.trim()) {
        const res = await apiFetch<{ payload_id: string; job_id: string }>("/v1/ingest/documents", actor, {
          method: "POST",
          body: JSON.stringify({
            source_id: chosenSource,
            type: manualType,
            bucket: manualBucket,
            title: manualTitle.trim() || `Manual ${manualType} submission`,
            url: manualUrl.trim() || null,
            text: manualBody.trim(),
            content_type: "text/plain",
          }),
        });
        setManualNotice(`รับข้อความแล้ว และจะนำไปอ่านต่อ`);
      } else {
        const urls = manualUrl
          .split(",")
          .map((u) => u.trim())
          .filter(Boolean);
        const res = await apiFetch<{ payload_ids: string[]; job_ids: string[] }>("/v1/ingest/urls", actor, {
          method: "POST",
          body: JSON.stringify({
            source_id: chosenSource,
            type: manualType,
            bucket: manualBucket,
            urls,
            note: manualTitle.trim() || "Manual URL batch from console",
          }),
        });
        setManualNotice("รับลิงก์แล้ว");
      }
      setManualTitle("");
      setManualBody("");
      setManualUrl("");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Manual ingest failed");
    }
  };

  const canWrite = actor.role !== "viewer";
  const FORMAT_CHIPS = ["PDF", "DOCX", "HTML", "MD", "TXT", "CSV", "PNG/OCR", "ZIP"];

  return (
    <div className="space-y-4">
      <PageHeader
        icon={<UploadCloud className="h-5 w-5" />}
        title="ส่งเอกสาร · Ingestion Studio"
        subtitle="อัปโหลดรายงานหรือ PDF (On-Premises) หรือวางข่าว/ลิงก์ (Online) — ระบบกำกับ Origin, เจ้าของข้อมูล และส่งเข้า Step 1–7"
      />

      {error && <Notice tone="error">{error}</Notice>}
      {lineNotice && <Notice tone="success">{lineNotice}</Notice>}
      {manualNotice && (
        <Notice tone="info" testId="manual-ingest-notice">
          {manualNotice}
        </Notice>
      )}

      <div className="grid gap-4 xl:grid-cols-2">
        {/* ------------------------------------------------------------ left: On-Premises upload */}
        <section className="f-card overflow-hidden" data-testid="upload-onprem-card">
          <div className="flex items-center justify-between border-b border-line bg-[#E6F4EA]/50 px-4 py-2.5">
            <h3 className="text-[14px] font-semibold text-[#107C41]">On-Premises Multi-Format Upload</h3>
            <OriginBadge origin="on_prem" />
          </div>
          <div className="space-y-4 p-4">
            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <label htmlFor="upload-doc-type" className="mb-1 block text-[11px] font-semibold text-slate-600">
                  ประเภทเอกสาร
                </label>
                <select id="upload-doc-type" value={docType} onChange={(e) => setDocType(e.target.value)} className="f-select w-full">
                  <option value="report">รายงานวิจัย</option>
                  <option value="law">กฎหมายหรือประกาศ</option>
                  <option value="agency">เอกสารหน่วยงาน</option>
                  <option value="news">ข่าว</option>
                </select>
              </div>
              <div>
                <label htmlFor="upload-bucket" className="mb-1 block text-[11px] font-semibold text-slate-600">
                  เรื่องที่เกี่ยวกับ
                </label>
                <select id="upload-bucket" value={bucket} onChange={(e) => setBucket(e.target.value)} className="f-select w-full">
                  {Object.entries(TOPIC_LABELS).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="hidden">
                <input id="upload-source-id" type="text" value={sourceId} readOnly />
              </div>
              <div>
                <label htmlFor="upload-title" className="mb-1 block text-[11px] font-semibold text-slate-600">
                  ชื่อเรื่อง (ไม่บังคับ)
                </label>
                <input id="upload-title" type="text" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="ใช้ชื่อไฟล์หากเว้นว่าง" className="f-input" />
              </div>
              <div>
                <label htmlFor="upload-owner" className="mb-1 block text-[11px] font-semibold text-slate-600">
                  เจ้าของข้อมูล (Data Owner)
                </label>
                <select id="upload-owner" data-testid="upload-owner-select" value={ownerId} onChange={(e) => setOwnerId(e.target.value)} className="f-select w-full">
                  <option value="">— ไม่ระบุ —</option>
                  {owners.map((o) => (
                    <option key={o.owner_id} value={o.owner_id}>
                      {o.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <label
              htmlFor="upload-file-input"
              className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed border-[#A7D7B9] bg-[#E6F4EA]/30 p-8 text-center transition hover:bg-[#E6F4EA]/60 ${
                canWrite ? "" : "pointer-events-none opacity-50"
              }`}
            >
              <UploadCloud className="h-10 w-10 text-[#107C41]" />
              <span className="mt-2 text-[14px] font-semibold text-slate-900">คลิกเพื่อเลือกไฟล์ หรือลากไฟล์มาวางที่นี่</span>
              <span className="mt-1 text-xs text-slate-500">PDF · DOCX · HTML · TXT · MD · CSV · PNG/JPG (OCR ไทย/อังกฤษ) · ZIP · สูงสุด 50 MB</span>
              <div className="mt-2 flex flex-wrap justify-center gap-1">
                {FORMAT_CHIPS.map((f) => (
                  <span key={f} className="f-pill border-[#A7D7B9] bg-white font-mono text-[10px] text-[#107C41]">
                    {f}
                  </span>
                ))}
              </div>
              <input
                id="upload-file-input"
                type="file"
                multiple
                data-testid="upload-file-input"
                className="hidden"
                onChange={(e) => {
                  void handleFiles(e.target.files);
                  e.target.value = "";
                }}
              />
            </label>
          </div>
        </section>

        {/* ------------------------------------------------------------ right: Online quick ingest */}
        <section className="f-card overflow-hidden" data-testid="upload-online-card">
          <div className="flex items-center justify-between border-b border-line bg-[#EBF3FC]/60 px-4 py-2.5">
            <h3 className="text-[14px] font-semibold text-[#0F6CBD]">ส่งข้อความหรือลิงก์เพิ่ม (ไม่ใช่ไฟล์)</h3>
            <OriginBadge origin="online" />
          </div>
          <div className="space-y-4 p-4">
            <div>
              <div className="f-section-title mb-1.5">ตัวอย่างลิงก์ข่าวจริง (คลิกเพื่อใส่ช่อง URL)</div>
              <div className="flex flex-wrap gap-1.5" data-testid="preset-url-pills">
                {PRESET_NEWS_URLS.map((p) => (
                  <span key={p.url} className="inline-flex items-center overflow-hidden rounded-full border border-[#B4D6FA] bg-white text-[11px] font-semibold text-[#0F6CBD]">
                    <button
                      type="button"
                      disabled={!canWrite}
                      onClick={() => setManualUrl((cur) => (cur.trim() ? `${cur.trim()}, ${p.url}` : p.url))}
                      className="inline-flex items-center gap-1 px-2 py-0.5 hover:bg-[#EBF3FC] disabled:opacity-50"
                    >
                      <Globe className="h-3 w-3" /> {p.label}
                    </button>
                    <a href={p.url} target="_blank" rel="noopener noreferrer" className="border-l border-[#B4D6FA] px-1.5 py-1 hover:bg-[#EBF3FC]" aria-label={`เปิด ${p.label}`}>
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  </span>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <h4 className="text-[13px] font-semibold text-slate-800">ข้อความจากกลุ่มข่าว</h4>
              <form onSubmit={(e) => void handleLineWebhook(e)} className="grid gap-2 md:grid-cols-5">
                <select aria-label="LINE Group" value={lineGroup} onChange={(e) => setLineGroup(e.target.value)} disabled={!canWrite} className="f-select">
                  <option value="Cybercrime-HR">Cybercrime-HR</option>
                  <option value="AI-HR">AI-HR</option>
                  <option value="กลุ่มข่าวกรอง">กลุ่มข่าวกรอง</option>
                </select>
                <input
                  type="text"
                  data-testid="line-webhook-text"
                  value={lineText}
                  onChange={(e) => setLineText(e.target.value)}
                  disabled={!canWrite}
                  placeholder="ข้อความข่าวด่วนจากกลุ่ม LINE (เช่น ดศ. เร่งตั้งศูนย์รับมือ Deepfake)"
                  className="f-input md:col-span-3"
                />
                <button
                  type="submit"
                  disabled={!canWrite}
                  data-testid="line-webhook-submit"
                  className="inline-flex items-center justify-center gap-2 rounded-md bg-[#107C41] px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-[#0B5A2F] disabled:opacity-40"
                >
                  ส่งข้อความ
                </button>
              </form>
            </div>

            <div className="space-y-2">
              <h4 className="text-[13px] font-semibold text-slate-800">วางข่าวหรือลิงก์เอง</h4>
              <form onSubmit={(e) => void handleManualIngest(e)} className="grid gap-2 md:grid-cols-6">
                <select aria-label="Manual Channel Type" data-testid="manual-ingest-type" value={manualType} onChange={(e) => setManualType(e.target.value)} disabled={!canWrite} className="f-select">
                  <option value="news">ข่าว</option>
                  <option value="agency">หน่วยงาน</option>
                  <option value="law">กฎหมาย</option>
                  <option value="report">รายงาน</option>
                </select>
                <select aria-label="Manual Channel Bucket" value={manualBucket} onChange={(e) => setManualBucket(e.target.value)} disabled={!canWrite} className="f-select">
                  {Object.entries(TOPIC_LABELS).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
                <input
                  type="text"
                  data-testid="manual-ingest-title"
                  value={manualTitle}
                  onChange={(e) => setManualTitle(e.target.value)}
                  disabled={!canWrite}
                  placeholder="หัวข้อข่าว / ชื่อประกาศ"
                  className="f-input md:col-span-4"
                />
                <input
                  type="text"
                  data-testid="manual-ingest-url"
                  value={manualUrl}
                  onChange={(e) => setManualUrl(e.target.value)}
                  disabled={!canWrite}
                  placeholder="URL (https://...) หรือคั่นด้วย ,"
                  className="f-input md:col-span-6"
                />
                <textarea
                  rows={3}
                  data-testid="manual-ingest-body"
                  value={manualBody}
                  onChange={(e) => setManualBody(e.target.value)}
                  disabled={!canWrite}
                  placeholder="วางข้อความข่าว / มาตรากฎหมาย (หากเว้นว่างจะดึงจาก URL ด้านบน)"
                  className="f-input md:col-span-6"
                />
                <button
                  type="submit"
                  disabled={!canWrite}
                  data-testid="manual-ingest-submit"
                  className="f-btn-primary md:col-span-6"
                >
                  <Send className="h-4 w-4" /> ส่งข้อความนี้
                </button>
              </form>
            </div>
          </div>
        </section>
      </div>

      {/* Per-file status list */}
      <div className="f-card-pad">
        <h3 className="mb-3 flex items-center gap-2 text-[14px] font-semibold text-slate-900">
          <FileUp className="h-4 w-4 text-[#0F6CBD]" />
          รายการไฟล์ที่อัปโหลดในเซสชันนี้
        </h3>
        <div className="space-y-2" data-testid="upload-status-list">
          {items.map((it) => (
            <div
              key={it.id}
              data-testid={`upload-item-${it.filename}`}
              className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-line bg-[#FAFBFD] px-4 py-2.5 text-sm"
            >
              <div>
                <div className="font-medium text-slate-900">{it.filename}</div>
                <div className="text-xs text-slate-500">{(it.size / 1024).toFixed(1)} KB</div>
                {it.error && <div className="mt-1 text-xs text-[#C50F1F]">{it.error}</div>}
              </div>
              <span className={`rounded-full px-3 py-1 text-xs font-semibold ${jobStateBadgeClass(it.state)}`}>
                <span className="sr-only">{it.state}</span>
                {STATE_LABELS[it.state] || it.state}
              </span>
            </div>
          ))}
          {items.length === 0 && <p className="py-6 text-center text-sm text-slate-400">ยังไม่มีไฟล์ที่อัปโหลด</p>}
        </div>
      </div>
    </div>
  );
};
