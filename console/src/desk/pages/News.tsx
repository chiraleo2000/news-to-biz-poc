import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FolderCog, Search, Star } from "lucide-react";
import { AuthUser } from "../../api";
import { DeskGroup, NewsPage as NewsResult, Topic, desk, attempt } from "../api";
import { GroupManagerPanel } from "../GroupSelect";
import { Card, Empty, ErrorNote, Loading, NewsRow, Page } from "../ui";
import { NewsDrawer } from "./NewsDrawer";

const SOURCE_OPTIONS: { key: string; label: string }[] = [
  { key: "ai", label: "เทคโนโลยีและ AI" },
  { key: "gov", label: "หน่วยงานรัฐ" },
  { key: "police", label: "อาชญากรรม" },
  { key: "cyber", label: "ภัยไซเบอร์" },
  { key: "law", label: "กฎหมาย" },
  { key: "manual", label: "เพิ่มโดยผู้ใช้" },
];

export interface NewsFilters {
  topicId?: number;
  source?: string;
  groupId?: number;
  starred?: boolean;
}

export const NewsPage: React.FC<{ user: AuthUser; initial?: NewsFilters; onToast: (t: string) => void }> = ({ user, initial, onToast }) => {
  const [q, setQ] = useState("");
  const [typed, setTyped] = useState("");
  const [source, setSource] = useState(initial?.source || "");
  const [groupId, setGroupId] = useState<number | undefined>(initial?.groupId);
  const [days, setDays] = useState(0);
  const [importantOnly, setImportantOnly] = useState(false);
  const [starred, setStarred] = useState(!!initial?.starred);
  const [showHidden, setShowHidden] = useState(false);
  const [topicId, setTopicId] = useState<number | undefined>(initial?.topicId);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [groups, setGroups] = useState<DeskGroup[]>([]);
  const [manageGroups, setManageGroups] = useState(false);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<NewsResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const canEdit = user.role !== "viewer";

  const loadGroups = useCallback(() => {
    desk.groups(user, "news").then(setGroups).catch(() => setGroups([]));
  }, [user]);

  useEffect(() => {
    loadGroups();
    if (canEdit) desk.topics(user).then(setTopics).catch(() => setTopics([]));
  }, [user, canEdit, loadGroups]);

  const params = useMemo(
    () => ({
      q,
      source,
      group_id: groupId,
      days: days || undefined,
      importance: importantOnly ? "high" : "",
      starred,
      show_hidden: showHidden,
      topic_id: topicId,
      page,
      size: 20,
    }),
    [q, source, groupId, days, importantOnly, starred, showHidden, topicId, page]
  );

  const loadSeq = useRef(0);
  const load = useCallback(() => {
    const seq = ++loadSeq.current;
    setError(null);
    desk
      .news(user, params)
      .then((res) => {
        if (seq === loadSeq.current) setData(res);
      })
      .catch((e) => {
        if (seq === loadSeq.current) setError(e instanceof Error ? e.message : "โหลดไม่ได้");
      });
  }, [user, params]);
  useEffect(load, [load]);

  const quickStar = (id: string, value: boolean) =>
    attempt(async () => {
      await desk.mark(user, id, { starred: value });
      onToast(value ? "ติดดาวแล้ว" : "เอาดาวออกแล้ว");
      load();
    }, onToast);
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1;
  const topicName = topics.find((t) => t.topic_id === topicId)?.name;
  const activeGroupName = groups.find((g) => g.group_id === groupId)?.name;

  return (
    <Page
      title="คลังข่าว"
      hint="ค้นหาและคัดข่าวแยกตามกลุ่มและแหล่งข่าวในที่เดียว"
      actions={
        canEdit ? (
          <button type="button" className="f-btn" onClick={() => setManageGroups((v) => !v)}>
            <FolderCog className="h-4 w-4" /> จัดการกลุ่ม
          </button>
        ) : undefined
      }
    >
      {manageGroups && canEdit && (
        <GroupManagerPanel
          user={user}
          scope="news"
          groups={groups}
          onChanged={() => {
            loadGroups();
            load();
          }}
          onToast={onToast}
          onClose={() => setManageGroups(false)}
        />
      )}

      <Card className="p-4">
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            setPage(1);
            setQ(typed.trim());
          }}
        >
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input className="f-input !py-2 !pl-9 !text-[14px]" placeholder="ค้นหา เช่น คลาวด์ภาครัฐ, หลอกลงทุน, PDPA" value={typed} onChange={(e) => setTyped(e.target.value)} />
          </div>
          <button type="submit" className="f-btn-primary !px-4">ค้นหา</button>
        </form>

        <div className="mt-3 flex flex-wrap items-center gap-2" data-testid="news-group-chips">
          <button
            type="button"
            onClick={() => {
              setPage(1);
              setGroupId(undefined);
            }}
            className={`rounded-full border px-3 py-1 text-[13px] ${
              groupId === undefined ? "border-[#0F6CBD] bg-[#EBF3FC] font-medium text-[#0F6CBD]" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            ทั้งหมด
          </button>
          {groups.map((g) => {
            const active = groupId === g.group_id;
            const cnt = data?.by_group?.[String(g.group_id)] ?? g.news_count;
            return (
              <button
                key={g.group_id}
                type="button"
                data-testid={`group-chip-${g.group_id}`}
                onClick={() => {
                  setPage(1);
                  setGroupId(active ? undefined : g.group_id);
                }}
                className={`rounded-full border px-3 py-1 text-[13px] ${
                  active ? "border-[#0F6CBD] bg-[#EBF3FC] font-medium text-[#0F6CBD]" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {g.name} ({cnt.toLocaleString("th-TH")})
              </button>
            );
          })}
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-3 text-[13px] text-slate-700">
          <select className="f-select" value={source} onChange={(e) => { setPage(1); setSource(e.target.value); }}>
            <option value="">ทุกแหล่งข่าว</option>
            {SOURCE_OPTIONS.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
          </select>
          <select className="f-select" value={days} onChange={(e) => { setPage(1); setDays(Number(e.target.value)); }}>
            <option value={0}>ทุกช่วงเวลา</option>
            <option value={7}>7 วันล่าสุด</option>
            <option value={30}>30 วันล่าสุด</option>
            <option value={90}>3 เดือนล่าสุด</option>
          </select>
          {canEdit && topics.length > 0 && (
            <select className="f-select" value={topicId ?? ""} onChange={(e) => { setPage(1); setTopicId(e.target.value ? Number(e.target.value) : undefined); }}>
              <option value="">ทุกหัวข้อ</option>
              {topics.map((t) => <option key={t.topic_id} value={t.topic_id}>หัวข้อ: {t.name}</option>)}
            </select>
          )}
          <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={importantOnly} onChange={(e) => { setPage(1); setImportantOnly(e.target.checked); }} /> เฉพาะข่าวสำคัญ</label>
          {canEdit && <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={starred} onChange={(e) => { setPage(1); setStarred(e.target.checked); }} /> เฉพาะที่ติดดาว</label>}
          {canEdit && <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={showHidden} onChange={(e) => { setPage(1); setShowHidden(e.target.checked); }} /> แสดงข่าวที่ซ่อนไว้</label>}
        </div>
      </Card>

      <div className="mb-2 mt-5 text-[13px] text-slate-600">
        {data ? (
          <>
            พบ {data.total.toLocaleString("th-TH")} ข่าว
            {activeGroupName && <> ในกลุ่ม “{activeGroupName}”</>}
            {q && <> สำหรับ “{q}”</>}
            {topicName && <> ในหัวข้อ “{topicName}”</>}
          </>
        ) : (
          " "
        )}
      </div>
      <ErrorNote text={error} />
      {!data && !error && <Loading />}
      {data?.items.length === 0 && <Empty title="ไม่พบข่าวที่ตรงเงื่อนไข" hint="ลองลดตัวกรองหรือเปลี่ยนคำค้น" />}
      {data?.items.length ? (
        <Card>
          {data.items.map((n) => (
            <NewsRow
              key={n.item_id}
              item={n}
              onOpen={() => setOpen(n.item_id)}
              right={
                canEdit ? (
                  <button type="button" aria-label="ติดดาว" onClick={() => void quickStar(n.item_id, !n.starred)} className="rounded-md p-1.5 hover:bg-slate-100">
                    <Star className={`h-5 w-5 ${n.starred ? "fill-amber-400 text-amber-500" : "text-slate-300"}`} />
                  </button>
                ) : undefined
              }
            />
          ))}
        </Card>
      ) : null}
      {data && pages > 1 && (
        <div className="mt-4 flex items-center justify-center gap-3 text-[13px]">
          <button type="button" className="f-btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>ก่อนหน้า</button>
          <span className="text-slate-600">หน้า {page} จาก {pages}</span>
          <button type="button" className="f-btn" disabled={page >= pages} onClick={() => setPage(page + 1)}>ถัดไป</button>
        </div>
      )}
      <NewsDrawer user={user} itemId={open} onClose={() => setOpen(null)} onChanged={load} onToast={onToast} />
    </Page>
  );
};
