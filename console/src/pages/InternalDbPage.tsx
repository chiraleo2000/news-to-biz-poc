import React, { useEffect, useState } from "react";
import { FileUp, FolderLock, Plus } from "lucide-react";
import { AuthUser, apiFetch } from "../api";

interface InternalLib {
  db_target: string;
  count: number;
}

interface InternalRec {
  record_id: string;
  db_target: string;
  file_id: string;
  version: number;
  owner: string;
  s3_key: string;
  title: string | null;
  fields: Record<string, unknown>;
  status: string;
}

const DB_LABELS: Record<string, string> = {
  laws: "กฎหมาย",
  standards: "มาตรฐาน",
  presales: "ก่อนขาย",
  postsales: "หลังขาย",
  partners: "พาร์ทเนอร์",
  capability: "ความสามารถของเรา",
  agency: "หน่วยงาน",
  domain: "โดเมนที่โฟกัส",
};

const TEXT_EXTS = new Set(["txt", "md", "json", "csv", "html", "htm"]);

export const InternalDbPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [libs, setLibs] = useState<InternalLib[]>([]);
  const [activeDb, setActiveDb] = useState("partners");
  const [records, setRecords] = useState<InternalRec[]>([]);
  const [title, setTitle] = useState("");
  const [filename, setFilename] = useState("TOR-AI-Audit-2570.md");
  const [content, setContent] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadLibs = async () => {
    const res = await apiFetch<{ libraries: InternalLib[] }>("/v1/internal", actor);
    setLibs(res.libraries);
  };

  const loadRecords = async (db: string) => {
    const res = await apiFetch<InternalRec[]>(`/v1/internal/${db}`, actor);
    setRecords(res);
  };

  useEffect(() => {
    void loadLibs();
    void loadRecords(activeDb);
  }, [activeDb]);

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
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Internal upload failed");
    }
  };

  const canUpload = actor.role === "admin" || actor.role === "user";

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-900">ความรู้ในบริษัท</h2>
        <p className="text-sm text-slate-500">
          พาร์ทเนอร์ งานก่อนขาย งานหลังขาย และความสามารถด้านระบบราชการ เครือข่าย และความปลอดภัย
        </p>
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div>
      )}
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>
      )}

      {/* 8 Library Tabs */}
      <div className="grid grid-cols-2 gap-2.5 md:grid-cols-4">
        {libs.map((l) => (
          <button
            key={l.db_target}
            type="button"
            data-testid={`internal-lib-${l.db_target}`}
            onClick={() => setActiveDb(l.db_target)}
            className={`rounded-xl border p-3 text-left transition ${
              activeDb === l.db_target
                ? "border-teal-600 bg-teal-50 text-teal-950"
                : "border-slate-200 bg-white hover:bg-slate-50"
            }`}
          >
            <div className="text-xs font-semibold">{DB_LABELS[l.db_target] || l.db_target}</div>
            <div className="mt-1 text-lg font-bold">{l.count} รายการ</div>
          </button>
        ))}
      </div>

      {/* Upload Form */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h3 className="flex items-center gap-2 text-base font-semibold text-slate-900">
            <FolderLock className="h-4 w-4 text-teal-600" />
            เพิ่มรายการใน {DB_LABELS[activeDb] || activeDb}
          </h3>
          <label
            htmlFor="internal-file-picker"
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-teal-300 bg-teal-50 px-3 py-1.5 text-xs font-medium text-teal-800 hover:bg-teal-100 ${
              canUpload ? "" : "pointer-events-none opacity-40"
            }`}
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
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm md:col-span-2"
          />
          <input
            type="text"
            placeholder="ชื่อไฟล์ (เช่น TOR.pdf)"
            value={filename}
            onChange={(e) => setFilename(e.target.value)}
            disabled={!canUpload}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={!canUpload}
            data-testid="internal-upload-btn"
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-teal-600 px-4 py-2 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-40"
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
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm md:col-span-4"
          />
        </form>
      </div>

      {/* Records List */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm" data-testid="internal-records-list">
        <h3 className="mb-3 text-base font-semibold text-slate-900">{DB_LABELS[activeDb] || "รายการ"}</h3>
        <div className="space-y-2.5">
          {records.map((r) => {
            const fields = r.fields || {};
            const lines = ["services", "strengths", "role", "need", "covers", "mandate", "profile", "delivered"]
              .map((key) => fields[key])
              .filter((value) => value !== undefined && value !== null);
            return (
            <div key={r.record_id} className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
              <div className="text-sm font-semibold text-slate-900">{r.title || r.file_id}</div>
              <div className="mt-1 space-y-1 text-sm text-slate-600">
                {lines.length === 0 ? (
                  <p>{String(fields.name || fields.title || "")}</p>
                ) : (
                  lines.map((line) => (
                    <p key={String(line)}>{Array.isArray(line) ? line.join(" · ") : String(line)}</p>
                  ))
                )}
              </div>
            </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
