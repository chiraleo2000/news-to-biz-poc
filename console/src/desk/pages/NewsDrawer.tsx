import React, { useCallback, useEffect, useState } from "react";
import { Bot, EyeOff, ExternalLink, FileText, Flag, Star } from "lucide-react";
import { AuthUser } from "../../api";
import { NewsDetail, desk, openFile, thaiDate, attempt } from "../api";
import { Drawer, ErrorNote, GroupBadge, Loading, ReviewBadge, SourceBadge, Tag } from "../ui";

const ACTION_WORDS: Record<string, string> = {
  ask: "ขอให้ตรวจ",
  confirm: "ยืนยันว่าถูกต้อง",
  correct: "แก้ไขข้อมูล",
  reject: "ตัดข่าวออก",
};
const FIELD_WORDS: Record<string, string> = { title: "หัวข้อ", summary: "สรุป", category: "หมวด", agency: "หน่วยงาน", tags: "คำสำคัญ" };

export const NewsDrawer: React.FC<{
  user: AuthUser;
  itemId: string | null;
  onClose: () => void;
  onChanged?: () => void;
  onToast: (t: string) => void;
}> = ({ user, itemId, onClose, onChanged, onToast }) => {
  const [item, setItem] = useState<NewsDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [askOpen, setAskOpen] = useState(false);
  const [askText, setAskText] = useState("");
  const [busy, setBusy] = useState(false);
  const canEdit = user.role !== "viewer";

  const load = useCallback(async () => {
    if (!itemId) return;
    setItem(null);
    setError(null);
    try {
      const d = await desk.detail(user, itemId);
      setItem(d);
      setNote(d.note || "");
    } catch (e) {
      setError(e instanceof Error ? e.message : "โหลดข่าวไม่ได้");
    }
  }, [itemId, user]);

  useEffect(() => {
    void load();
    setAskOpen(false);
  }, [load]);

  const mark = (body: { starred?: boolean; hidden?: boolean; note?: string }, msg: string) =>
    attempt(async () => {
      if (!item) return;
      const r = await desk.mark(user, item.item_id, body);
      setItem({ ...item, starred: r.starred, hidden: r.hidden, note: r.note });
      onToast(msg);
      onChanged?.();
    }, onToast);

  const runAi = async () => {
    if (!item) return;
    setBusy(true);
    try {
      const ai = await desk.analyze(user, item.item_id);
      setItem({ ...item, ai });
      onToast(ai.outcome === "ai" ? "AI สรุปข่าวนี้แล้ว" : ai.problem || "ใช้สรุปอย่างง่ายแทน");
    } catch (e) {
      onToast(e instanceof Error ? e.message : "สรุปไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  const aiIdleLabel = item?.ai ? "สรุปใหม่" : "ให้ AI สรุป";
  const aiButtonLabel = busy ? "กำลังสรุป…" : aiIdleLabel;

  return (
    <Drawer open={!!itemId} onClose={onClose}>
      {!item && !error && <div className="px-6"><Loading /></div>}
      <div className="px-6 pt-6"><ErrorNote text={error} /></div>
      {item && (
        <div className="px-6 pb-10">
          <div className="mb-2 flex flex-wrap items-center gap-2 pr-8 text-[13px] text-slate-500">
            <SourceBadge sourceKey={item.source_key} label={item.source_label} />
            {item.group_name && <GroupBadge name={item.group_name} color={item.group_color} />}
            <span>{thaiDate(item.published_at)}</span>
            <ReviewBadge state={item.review_status} />
          </div>
          <h2 className="text-[20px] font-semibold leading-snug text-slate-900">{item.title}</h2>
          {(item.agency || item.publisher) && (
            <div className="mt-1 text-[14px] text-slate-600">
              {item.agency && <>หน่วยงาน: {item.agency}</>} {item.publisher && item.publisher !== item.agency && <>• แหล่ง: {item.publisher}</>}
            </div>
          )}

          <div className="mt-4 flex flex-wrap gap-2">
            {canEdit && (
              <button type="button" className={item.starred ? "f-btn-primary" : "f-btn"} onClick={() => void mark({ starred: !item.starred }, item.starred ? "เอาดาวออกแล้ว" : "ติดดาวแล้ว")}>
                <Star className="h-4 w-4" /> {item.starred ? "ติดดาวแล้ว" : "ติดดาว"}
              </button>
            )}
            {canEdit && (
              <button type="button" className="f-btn" onClick={() => void mark({ hidden: !item.hidden }, item.hidden ? "แสดงข่าวนี้อีกครั้ง" : "ซ่อนข่าวนี้แล้ว")}>
                <EyeOff className="h-4 w-4" /> {item.hidden ? "เลิกซ่อน" : "ไม่เกี่ยวกับฉัน"}
              </button>
            )}
            {canEdit && (
              <button type="button" className="f-btn" onClick={() => setAskOpen((v) => !v)}>
                <Flag className="h-4 w-4" /> แจ้งข้อมูลผิด
              </button>
            )}
            {item.url && (
              <a className="f-btn" href={item.url} target="_blank" rel="noreferrer">
                <ExternalLink className="h-4 w-4" /> อ่านต้นฉบับ
              </a>
            )}
            {item.has_file && (
              <button type="button" className="f-btn" onClick={() => void openFile(item.item_id).catch(() => onToast("เปิดไฟล์ไม่ได้"))}>
                <FileText className="h-4 w-4" /> เปิดไฟล์ต้นฉบับ
              </button>
            )}
          </div>

          {askOpen && (
            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3">
              <div className="text-[13px] text-amber-900">บอกผู้ตรวจว่าตรงไหนผิด (ไม่บังคับ)</div>
              <textarea className="f-input mt-2" rows={2} value={askText} onChange={(e) => setAskText(e.target.value)} placeholder="เช่น ชื่อหน่วยงานไม่ถูก" />
              <button
                type="button"
                className="f-btn-primary mt-2"
                onClick={() =>
                  void attempt(async () => {
                    const r = await desk.askReview(user, item.item_id, askText);
                    onToast(r.message);
                    setAskOpen(false);
                    setAskText("");
                    void load();
                    onChanged?.();
                  }, onToast)
                }
              >
                ส่งให้ผู้ตรวจ
              </button>
            </div>
          )}

          {item.business_note && (
            <section className="mt-5 rounded-lg border border-emerald-200 bg-emerald-50/60 p-4">
              <div className="text-[13px] font-semibold text-emerald-900">ประเด็นที่น่าสนใจสำหรับธุรกิจ</div>
              <p className="mt-1 whitespace-pre-line text-[14px] leading-relaxed text-emerald-950">{item.business_note}</p>
            </section>
          )}

          <section className="mt-4 rounded-lg border border-slate-200 p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[13px] font-semibold text-slate-800">
                <Bot className="h-4 w-4" /> สรุปโดย AI
              </div>
              {canEdit && (
                <div className="flex items-center gap-2">
                  {busy && <span className="text-[12px] text-slate-500">AI กำลังอ่านข่าว อาจใช้เวลา 1-2 นาที</span>}
                  <button type="button" className="f-btn f-btn-sm" disabled={busy} onClick={() => void runAi()}>
                    {aiButtonLabel}
                  </button>
                </div>
              )}
            </div>
            {item.ai ? (
              <div className="mt-2 space-y-2 text-[14px] leading-relaxed text-slate-800">
                <p>{item.ai.summary}</p>
                {item.ai.business_angle && <p className="text-slate-700"><span className="font-medium">โอกาส: </span>{item.ai.business_angle}</p>}
                {item.ai.outcome !== "ai" && <p className="text-[12px] text-slate-500">{item.ai.problem}</p>}
              </div>
            ) : (
              <p className="mt-2 text-[13px] text-slate-500">ยังไม่มีสรุปจาก AI</p>
            )}
          </section>

          {item.tags.length > 0 && (
            <div className="mt-4 flex flex-wrap gap-1.5">
              {item.tags.map((t) => <Tag key={t}>{t}</Tag>)}
            </div>
          )}

          <section className="mt-5">
            <div className="text-[13px] font-semibold text-slate-800">เนื้อหาข่าว</div>
            <div className="mt-2 whitespace-pre-line text-[14px] leading-7 text-slate-800">{item.body || item.summary}</div>
          </section>

          {canEdit && (
            <section className="mt-6">
              <div className="text-[13px] font-semibold text-slate-800">บันทึกของฉัน</div>
              <textarea className="f-input mt-2" rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="จดสิ่งที่ต้องทำต่อ เช่น ส่งให้ทีมขาย" />
              <button type="button" className="f-btn mt-2" disabled={note === (item.note || "")} onClick={() => void mark({ note }, "บันทึกแล้ว")}>
                บันทึก
              </button>
            </section>
          )}

          {item.history.length > 0 && (
            <section className="mt-6">
              <div className="text-[13px] font-semibold text-slate-800">ประวัติการตรวจ</div>
              <ul className="mt-2 space-y-2">
                {item.history.map((h) => (
                  <li key={`${h.created_at}-${h.action}-${h.actor}`} className="text-[13px] text-slate-600">
                    <span className="text-slate-900">{ACTION_WORDS[h.action] || h.action}</span> โดย {h.actor} • {thaiDate(h.created_at, true)}
                    {h.note && <div className="text-slate-500">“{h.note}”</div>}
                    {Object.keys(h.changes || {}).length > 0 && (
                      <div className="text-slate-500">แก้: {Object.keys(h.changes).map((f) => FIELD_WORDS[f] || f).join(", ")}</div>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}
    </Drawer>
  );
};
