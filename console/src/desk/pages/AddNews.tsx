import React, { useCallback, useEffect, useState } from "react";
import { AuthUser } from "../../api";
import { DeskGroup, desk } from "../api";
import { GroupSelect } from "../GroupSelect";
import { Card, ErrorNote, Page } from "../ui";

export const AddNewsPage: React.FC<{
  user: AuthUser;
  onToast: (t: string) => void;
  onOpenNews: (groupId?: number) => void;
}> = ({ user, onToast, onOpenNews }) => {
  const [tab, setTab] = useState<"text" | "file">("text");
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  const [groups, setGroups] = useState<DeskGroup[]>([]);
  const [groupId, setGroupId] = useState<number | "">("");
  const [lastGroupId, setLastGroupId] = useState<number | undefined>(undefined);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const loadGroups = useCallback(async () => {
    const list = await desk.groups(user, "news");
    setGroups(list);
    setGroupId((prev) => {
      if (prev && list.some((g) => g.group_id === prev)) return prev;
      return (list.find((g) => !g.is_default) ?? list[0])?.group_id ?? "";
    });
  }, [user]);

  useEffect(() => {
    void loadGroups().catch(() => undefined);
  }, [loadGroups]);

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
    const chosenGroup = groups.find((g) => g.group_id === groupId);
    try {
      let r;
      if (tab === "text") {
        r = await desk.addNews(user, {
          title,
          text,
          url: url || undefined,
          group_id: groupId ? Number(groupId) : undefined,
          category: chosenGroup?.name,
        });
      } else {
        if (!file) throw new Error("เลือกไฟล์ก่อน");
        const form = new FormData();
        form.append("file", file);
        form.append("title", title);
        if (groupId) form.append("group_id", String(groupId));
        if (chosenGroup?.name) form.append("category", chosenGroup.name);
        r = await desk.addFile(user, form);
      }
      setLastGroupId(chosenGroup?.group_id);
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
    <Page title="เพิ่มข่าวหรือเอกสาร" hint="วางเนื้อหา ใส่ลิงก์ หรืออัปโหลดไฟล์ แล้วเลือกกลุ่ม รายการจะเข้าคลังข่าว จากนั้นเปิดดูได้ที่คลังข่าว">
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
                เนื้อหา <span className="text-slate-400">(อย่างน้อย 30 ตัวอักษร หรือเว้นว่างหากใส่ลิงก์ด้านล่าง)</span>
                <textarea className="f-input mt-1" rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder="วางเนื้อหาข่าวหรือสรุปสำคัญที่นี่" />
              </label>
              <label className="block text-[13px] text-slate-700">
                ลิงก์ต้นฉบับ <span className="text-slate-400">(ถ้ามี)</span>
                <input className="f-input mt-1" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://" />
              </label>
            </>
          ) : (
            <label className="block text-[13px] text-slate-700">
              <span>ไฟล์ (PDF, TXT, MD หรือ CSV)</span>
              <input className="mt-1 block w-full text-[13px]" type="file" accept=".pdf,.txt,.md,.csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </label>
          )}
          <GroupSelect
            user={user}
            scope="news"
            groups={groups}
            value={groupId}
            onChange={setGroupId}
            onGroupsChanged={loadGroups}
            onToast={onToast}
            label="กลุ่ม"
            testIdPrefix="add-news-group"
          />
          <ErrorNote text={error} />
          {done && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-[13px] text-emerald-900">
              {done}{" "}
              <button type="button" className="ml-2 underline" onClick={() => onOpenNews(lastGroupId)}>
                ไปที่คลังข่าว
              </button>
            </div>
          )}
          <button type="submit" className="f-btn-primary" disabled={busy}>{busy ? "กำลังเพิ่ม…" : "เพิ่มเข้าคลังข่าว"}</button>
        </form>
      </Card>
    </Page>
  );
};
