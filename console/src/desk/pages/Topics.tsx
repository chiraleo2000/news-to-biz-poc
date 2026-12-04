import React, { useCallback, useEffect, useState } from "react";
import { FolderCog, Trash2 } from "lucide-react";
import { AuthUser } from "../../api";
import { DeskGroup, Topic, desk, attempt } from "../api";
import { GroupManagerPanel, GroupSelect } from "../GroupSelect";
import { View } from "../Layout";
import { Card, Empty, ErrorNote, GroupBadge, Loading, Page, Tag } from "../ui";

const SOURCES = [
  { key: "ai", label: "เทคโนโลยีและ AI" },
  { key: "gov", label: "หน่วยงานรัฐ" },
  { key: "police", label: "อาชญากรรม" },
  { key: "cyber", label: "ภัยไซเบอร์" },
  { key: "law", label: "กฎหมาย" },
];

export const TopicsPage: React.FC<{
  user: AuthUser;
  onView: (v: View, opts?: { topicId?: number; groupId?: number }) => void;
  onToast: (t: string) => void;
}> = ({ user, onView, onToast }) => {
  const [topics, setTopics] = useState<Topic[] | null>(null);
  const [groups, setGroups] = useState<DeskGroup[]>([]);
  const [filterGroupId, setFilterGroupId] = useState<number | "all">("all");
  const [manageGroups, setManageGroups] = useState(false);

  const [name, setName] = useState("");
  const [words, setWords] = useState("");
  const [groupId, setGroupId] = useState<number | "">("");
  const [sourceKey, setSourceKey] = useState("");
  const [error, setError] = useState<string | null>(null);

  const loadGroups = useCallback(async () => {
    const list = await desk.groups(user, "news");
    setGroups(list);
    setGroupId((prev) => {
      if (prev && list.some((g) => g.group_id === prev)) return prev;
      return (list.find((g) => !g.is_default) ?? list[0])?.group_id ?? "";
    });
  }, [user]);

  const load = useCallback(() => {
    desk.topics(user).then(setTopics).catch((e) => setError(e instanceof Error ? e.message : "โหลดไม่ได้"));
    void loadGroups().catch(() => undefined);
  }, [user, loadGroups]);
  useEffect(load, [load]);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const keywords = words.split(/[,\n]/).map((w) => w.trim()).filter(Boolean);
    if (!keywords.length) {
      setError("ใส่คำที่ต้องการติดตามอย่างน้อย 1 คำ");
      return;
    }
    try {
      const t = await desk.addTopic(user, {
        name: name.trim(),
        keywords,
        sources: sourceKey ? [sourceKey] : [],
        group_id: groupId ? Number(groupId) : undefined,
      });
      onToast(`เพิ่มหัวข้อแล้ว พบ ${t.total} ข่าว`);
      setName("");
      setWords("");
      setSourceKey("");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "บันทึกไม่ได้");
    }
  };

  const visibleTopics = (topics || []).filter((t) => filterGroupId === "all" || t.group_id === filterGroupId);

  return (
    <Page
      title="หัวข้อที่ติดตาม"
      hint="ตั้งชื่อหัวข้อและคำที่ต้องการติดตาม แล้วกดบันทึก ระบบจะรวบรวมข่าวที่ตรงกันให้ทันที"
      actions={
        <button type="button" className="f-btn" onClick={() => setManageGroups((v) => !v)}>
          <FolderCog className="h-4 w-4" /> จัดการกลุ่ม
        </button>
      }
    >
      {manageGroups && (
        <GroupManagerPanel
          user={user}
          scope="news"
          groups={groups}
          onChanged={load}
          onToast={onToast}
          onClose={() => setManageGroups(false)}
        />
      )}

      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="p-5 lg:col-span-2">
          <h2 className="text-[16px] font-semibold text-slate-900">เพิ่มหัวข้อ</h2>
          <form className="mt-3 space-y-3" onSubmit={(e) => void save(e)}>
            <label className="block text-[13px] text-slate-700">
              <span>ชื่อหัวข้อ</span>
              <input className="f-input mt-1" value={name} onChange={(e) => setName(e.target.value)} placeholder="เช่น คลาวด์ภาครัฐ" required />
            </label>
            <label className="block text-[13px] text-slate-700">
              <span>คำค้นหา (คั่นด้วยจุลภาค)</span>
              <textarea className="f-input mt-1" rows={2} value={words} onChange={(e) => setWords(e.target.value)} placeholder="เช่น คลาวด์, cloud, ศูนย์ข้อมูล" required />
            </label>
            <GroupSelect
              user={user}
              scope="news"
              groups={groups}
              value={groupId}
              onChange={setGroupId}
              onGroupsChanged={loadGroups}
              onToast={onToast}
              testIdPrefix="topic-group"
            />
            <label className="block text-[13px] text-slate-700">
              แหล่งข่าว <span className="text-slate-400">(เลือกหรือไม่ก็ได้)</span>
              <select className="f-select mt-1 block w-full" value={sourceKey} onChange={(e) => setSourceKey(e.target.value)}>
                <option value="">ทุกแหล่งข่าว</option>
                {SOURCES.map((s) => (
                  <option key={s.key} value={s.key}>{s.label}</option>
                ))}
              </select>
            </label>
            <ErrorNote text={error} />
            <button type="submit" className="f-btn-primary w-full justify-center">บันทึกหัวข้อ</button>
          </form>
        </Card>

        <div className="lg:col-span-3">
          {groups.length > 0 && (
            <div className="mb-3 flex flex-wrap gap-1.5">
              <button
                type="button"
                onClick={() => setFilterGroupId("all")}
                className={`rounded-full border px-3 py-1 text-[12px] ${
                  filterGroupId === "all" ? "border-[#0F6CBD] bg-[#EBF3FC] font-medium text-[#0F6CBD]" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                ทั้งหมด ({topics?.length ?? 0})
              </button>
              {groups.map((g) => {
                const count = (topics || []).filter((t) => t.group_id === g.group_id).length;
                if (count === 0 && filterGroupId !== g.group_id) return null;
                return (
                  <button
                    key={g.group_id}
                    type="button"
                    onClick={() => setFilterGroupId(g.group_id)}
                    className={`rounded-full border px-3 py-1 text-[12px] ${
                      filterGroupId === g.group_id ? "border-[#0F6CBD] bg-[#EBF3FC] font-medium text-[#0F6CBD]" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    {g.name} ({count})
                  </button>
                );
              })}
            </div>
          )}

          {!topics && <Loading />}
          {topics && visibleTopics.length === 0 && (
            <Empty title="ยังไม่มีหัวข้อในกลุ่มนี้" hint="กรอกชื่อและคำค้นหาด้านซ้ายแล้วกด บันทึกหัวข้อ" />
          )}
          {visibleTopics.length > 0 && (
            <Card>
              {visibleTopics.map((t) => (
                <div key={t.topic_id} className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4 last:border-b-0">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[15px] font-medium text-slate-900">{t.name}</span>
                      <GroupBadge name={t.group_name} color={t.group_color} />
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-1.5">{t.keywords.map((k) => <Tag key={k}>{k}</Tag>)}</div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[12px] text-slate-500">
                      <span>{t.total} ข่าว • 30 วันล่าสุด {t.recent} ข่าว</span>
                      {t.sources.length > 0 && <span>• เฉพาะ {t.sources.map((s) => SOURCES.find((x) => x.key === s)?.label || s).join(", ")}</span>}
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    <select
                      aria-label={`ย้ายกลุ่มของ ${t.name}`}
                      className="f-select !py-1 !text-[12px]"
                      value={t.group_id ?? ""}
                      onChange={(e) =>
                        void attempt(async () => {
                          await desk.patchTopic(user, t.topic_id, { group_id: Number(e.target.value) });
                          onToast("เปลี่ยนกลุ่มหัวข้อแล้ว");
                          load();
                        }, onToast)
                      }
                    >
                      {groups.map((g) => (
                        <option key={g.group_id} value={g.group_id}>{g.name}</option>
                      ))}
                    </select>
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
