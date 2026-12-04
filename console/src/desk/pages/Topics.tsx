import React, { useCallback, useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import { AuthUser } from "../../api";
import { Topic, desk, attempt } from "../api";
import { View } from "../Layout";
import { Card, Empty, ErrorNote, Loading, Page, Tag } from "../ui";

const SOURCES = [
  { key: "ai", label: "เทคโนโลยีและ AI" },
  { key: "gov", label: "หน่วยงานรัฐ" },
  { key: "police", label: "อาชญากรรม" },
  { key: "cyber", label: "ภัยไซเบอร์" },
  { key: "law", label: "กฎหมาย" },
];

export const TopicsPage: React.FC<{
  user: AuthUser;
  onView: (v: View, opts?: { topicId?: number }) => void;
  onToast: (t: string) => void;
}> = ({ user, onView, onToast }) => {
  const [topics, setTopics] = useState<Topic[] | null>(null);
  const [name, setName] = useState("");
  const [words, setWords] = useState("");
  const [sources, setSources] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    desk.topics(user).then(setTopics).catch((e) => setError(e instanceof Error ? e.message : "โหลดไม่ได้"));
  }, [user]);
  useEffect(load, [load]);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const keywords = words.split(/[,\n]/).map((w) => w.trim()).filter(Boolean);
    try {
      const t = await desk.addTopic(user, { name: name.trim(), keywords, sources });
      onToast(`เพิ่มหัวข้อแล้ว พบ ${t.total} ข่าว`);
      setName("");
      setWords("");
      setSources([]);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "บันทึกไม่ได้");
    }
  };

  return (
    <Page title="หัวข้อที่ติดตาม" hint="บอกระบบว่าสนใจเรื่องอะไร แล้วระบบจะรวมข่าวเรื่องนั้นให้ ทั้งข่าวเก่าและข่าวที่เข้ามาใหม่">
      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="p-5 lg:col-span-2">
          <h2 className="text-[16px] font-semibold text-slate-900">เพิ่มหัวข้อ</h2>
          <form className="mt-3 space-y-3" onSubmit={(e) => void save(e)}>
            <label className="block text-[13px] text-slate-700">
              ชื่อหัวข้อ
              <input className="f-input mt-1" value={name} onChange={(e) => setName(e.target.value)} placeholder="เช่น คลาวด์ภาครัฐ" required />
            </label>
            <label className="block text-[13px] text-slate-700">
              คำที่ต้องการติดตาม (คั่นด้วยจุลภาค)
              <textarea className="f-input mt-1" rows={3} value={words} onChange={(e) => setWords(e.target.value)} placeholder="เช่น คลาวด์, cloud, ศูนย์ข้อมูล" required />
            </label>
            <div className="text-[13px] text-slate-700">
              จากแหล่งข่าว (ไม่เลือก = ทุกแหล่ง)
              <div className="mt-1.5 flex flex-wrap gap-2">
                {SOURCES.map((s) => (
                  <button
                    key={s.key}
                    type="button"
                    onClick={() => setSources((v) => (v.includes(s.key) ? v.filter((x) => x !== s.key) : [...v, s.key]))}
                    className={`rounded-full border px-3 py-1 text-[13px] ${sources.includes(s.key) ? "border-[#0F6CBD] bg-[#EBF3FC] text-[#0F6CBD]" : "border-slate-300 text-slate-700"}`}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
            </div>
            <ErrorNote text={error} />
            <button type="submit" className="f-btn-primary">บันทึกหัวข้อ</button>
          </form>
        </Card>

        <div className="lg:col-span-3">
          {!topics && <Loading />}
          {topics && topics.length === 0 && <Empty title="ยังไม่มีหัวข้อ" hint="เริ่มจากเรื่องที่ทีมขายหรือทีมโครงการถามบ่อย" />}
          {topics && topics.length > 0 && (
            <Card>
              {topics.map((t) => (
                <div key={t.topic_id} className="flex items-start justify-between gap-3 border-b border-slate-100 px-5 py-4 last:border-b-0">
                  <div className="min-w-0">
                    <div className="text-[15px] font-medium text-slate-900">{t.name}</div>
                    <div className="mt-1 flex flex-wrap gap-1.5">{t.keywords.map((k) => <Tag key={k}>{k}</Tag>)}</div>
                    <div className="mt-1.5 text-[12px] text-slate-500">
                      {t.total} ข่าว • 30 วันล่าสุด {t.recent} ข่าว
                      {t.sources.length > 0 && <> • เฉพาะ {t.sources.map((s) => SOURCES.find((x) => x.key === s)?.label || s).join(", ")}</>}
                    </div>
                  </div>
                  <div className="flex shrink-0 gap-2">
                    <button type="button" className="f-btn" onClick={() => onView("news", { topicId: t.topic_id })}>ดูข่าว</button>
                    <button
                      type="button"
                      className="f-btn"
                      aria-label="ลบหัวข้อ"
                      onClick={() =>
                        void attempt(async () => {
                          await desk.deleteTopic(user, t.topic_id);
                          onToast("ลบหัวข้อแล้ว");
                          load();
                        }, onToast)
                      }
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              ))}
            </Card>
          )}
        </div>
      </div>
    </Page>
  );
};
