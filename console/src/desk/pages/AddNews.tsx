import React, { useState } from "react";
import { AuthUser } from "../../api";
import { CATEGORIES, desk } from "../api";
import { Card, ErrorNote, Page } from "../ui";

export const AddNewsPage: React.FC<{ user: AuthUser; onToast: (t: string) => void; onOpenNews: () => void }> = ({ user, onToast, onOpenNews }) => {
  const [tab, setTab] = useState<"text" | "file">("text");
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  const [category, setCategory] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const reset = () => {
    setTitle("");
    setUrl("");
    setText("");
    setFile(null);
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      let r;
      if (tab === "text") {
        r = await desk.addNews(user, { title, text, url: url || undefined, category: category || undefined });
      } else {
        if (!file) throw new Error("เลือกไฟล์ก่อน");
        const form = new FormData();
        form.append("file", file);
        form.append("title", title);
        form.append("category", category);
        r = await desk.addFile(user, form);
      }
      setDone(r.message);
      onToast(r.message);
      if (r.result === "added") reset();
    } catch (err) {
      setError(err instanceof Error ? err.message : "เพิ่มไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Page title="เพิ่มข่าวหรือเอกสาร" hint="ข่าวหรือเอกสารที่เพิ่มจะเข้าคลังข่าวทันที และผู้ตรวจจะดูความถูกต้องอีกครั้ง">
      <Card className="max-w-3xl p-5">
        <div className="mb-4 flex gap-1 border-b border-slate-200">
          {(
            [
              ["text", "วางเนื้อหาหรือลิงก์"],
              ["file", "อัปโหลดไฟล์"],
            ] as const
          ).map(([k, label]) => (
            <button key={k} type="button" onClick={() => setTab(k)} className={`f-tab ${tab === k ? "f-tab-active" : ""}`}>
              {label}
            </button>
          ))}
        </div>
        <form className="space-y-3" onSubmit={(e) => void submit(e)}>
          <label className="block text-[13px] text-slate-700">
            หัวข้อ {tab === "file" && <span className="text-slate-400">(ไม่ใส่ก็ได้ ระบบใช้ชื่อไฟล์)</span>}
            <input className="f-input mt-1" value={title} onChange={(e) => setTitle(e.target.value)} required={tab === "text"} placeholder="เช่น กระทรวงฯ เปิดรับข้อเสนอระบบคลาวด์กลาง" />
          </label>
          {tab === "text" ? (
            <>
              <label className="block text-[13px] text-slate-700">
                ลิงก์ต้นฉบับ <span className="text-slate-400">(ถ้ามี)</span>
                <input className="f-input mt-1" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://" />
              </label>
              <label className="block text-[13px] text-slate-700">
                เนื้อหา <span className="text-slate-400">(ถ้าเว้นว่าง ระบบจะลองอ่านจากลิงก์ให้)</span>
                <textarea className="f-input mt-1" rows={8} value={text} onChange={(e) => setText(e.target.value)} />
              </label>
            </>
          ) : (
            <label className="block text-[13px] text-slate-700">
              ไฟล์ (PDF, TXT, MD หรือ CSV)
              <input className="mt-1 block w-full text-[13px]" type="file" accept=".pdf,.txt,.md,.csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </label>
          )}
          <label className="block text-[13px] text-slate-700">
            หมวด
            <select className="f-select mt-1 block" value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">ให้ระบบเลือก</option>
              {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </label>
          <ErrorNote text={error} />
          {done && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-[13px] text-emerald-900">
              {done} <button type="button" className="ml-2 underline" onClick={onOpenNews}>ไปที่คลังข่าว</button>
            </div>
          )}
          <button type="submit" className="f-btn-primary" disabled={busy}>{busy ? "กำลังเพิ่ม…" : "เพิ่มเข้าคลังข่าว"}</button>
        </form>
      </Card>
    </Page>
  );
};
