import React, { useCallback, useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { AuthUser } from "../../api";
import { Overview, desk, thaiDate } from "../api";
import { View } from "../Layout";
import { Card, Empty, ErrorNote, Loading, NewsRow, Page, SourceBadge, Stat } from "../ui";
import { NewsDrawer } from "./NewsDrawer";

export const HomePage: React.FC<{
  user: AuthUser;
  onView: (v: View, opts?: { topicId?: number; source?: string; starred?: boolean }) => void;
  onToast: (t: string) => void;
}> = ({ user, onView, onToast }) => {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const canEdit = user.role !== "viewer";
  const canReview = user.role === "reviewer" || user.role === "admin";

  const load = useCallback(() => {
    desk.overview(user).then(setData).catch((e) => setError(e instanceof Error ? e.message : "โหลดไม่ได้"));
  }, [user]);
  useEffect(load, [load]);

  if (error) return <Page title="หน้าแรก"><ErrorNote text={error} /></Page>;
  if (!data) return <Page title="หน้าแรก"><Loading /></Page>;

  return (
    <Page title={`สวัสดี ${user.display_name}`} hint={`ข่าวล่าสุดในระบบ ${thaiDate(data.newest)}`}>
      {user.role === "user" && (
        <Card className="mb-5 p-4">
          <div className="text-[15px] font-medium text-slate-900">เริ่มดูแลข้อมูลของคุณ</div>
          <p className="mt-1 text-[13px] text-slate-500">สามอย่างที่เจ้าของข้อมูลทำได้จากเมนูซ้าย</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button type="button" className="f-btn-primary" onClick={() => onView("add")}>อัปโหลดไฟล์หรือเพิ่มข่าว</button>
            <button type="button" className="f-btn" onClick={() => onView("topics")}>เพิ่มหัวข้อที่ติดตาม</button>
            <button type="button" className="f-btn" onClick={() => onView("urls")}>เพิ่มแหล่งจากลิงก์</button>
          </div>
        </Card>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="ข่าวทั้งหมด" value={data.total.toLocaleString("th-TH")} onClick={() => onView("news")} />
        <Stat label="แหล่งข่าว" value={data.sources.filter((s) => s.total > 0).length} note="ไทยและต่างประเทศ" />
        {canEdit && <Stat label="ข่าวที่ติดดาว" value={data.starred} onClick={() => onView("news", { starred: true })} />}
        {canReview ? (
          <Stat label="รอตรวจ" value={data.waiting_review} note="ข่าวที่ต้องตรวจความถูกต้อง" onClick={() => onView("review")} />
        ) : (
          <Stat label="หัวข้อที่ติดตาม" value={data.topics.length} onClick={canEdit ? () => onView("topics") : undefined} />
        )}
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-[16px] font-semibold text-slate-900">ข่าวเด่นจากทุกแหล่ง</h2>
            <button type="button" className="text-[13px] text-[#0F6CBD] hover:underline" onClick={() => onView("news")}>ดูทั้งหมด</button>
          </div>
          {data.highlights.length ? (
            <Card>{data.highlights.map((n) => <NewsRow key={n.item_id} item={n} onOpen={() => setOpen(n.item_id)} />)}</Card>
          ) : (
            <Empty title="ยังไม่มีข่าว" hint="เมื่อระบบนำข่าวเข้ามาแล้ว ข่าวเด่นจากแต่ละแหล่งจะแสดงที่นี่" />
          )}
        </div>

        <div className="space-y-6">
          {canEdit && (
            <div>
              <div className="mb-2 flex items-center justify-between">
                <h2 className="text-[16px] font-semibold text-slate-900">หัวข้อที่ติดตาม</h2>
                <button type="button" className="text-[13px] text-[#0F6CBD] hover:underline" onClick={() => onView("topics")}>จัดการ</button>
              </div>
              {data.topics.length ? (
                <Card>
                  {data.topics.map((t) => (
                    <button
                      key={t.topic_id}
                      type="button"
                      onClick={() => onView("news", { topicId: t.topic_id })}
                      className="flex w-full items-center justify-between border-b border-slate-100 px-4 py-3 text-left last:border-b-0 hover:bg-slate-50"
                    >
                      <div>
                        <div className="text-[14px] font-medium text-slate-900">{t.name}</div>
                        <div className="text-[12px] text-slate-500">{t.total} ข่าว • 30 วันล่าสุด {t.recent}</div>
                      </div>
                      <ChevronRight className="h-4 w-4 text-slate-400" />
                    </button>
                  ))}
                </Card>
              ) : (
                <Empty title="ยังไม่ได้ติดตามหัวข้อใด" hint="ตั้งหัวข้อเพื่อให้ระบบรวบรวมข่าวที่คุณสนใจ" action={<button type="button" className="f-btn-primary" onClick={() => onView("topics")}>ตั้งหัวข้อแรก</button>} />
              )}
            </div>
          )}

          <div>
            <h2 className="mb-2 text-[16px] font-semibold text-slate-900">แหล่งข่าว</h2>
            <Card>
              {data.sources.filter((s) => s.key !== "manual" || s.total > 0).map((s) => (
                <button
                  key={s.key}
                  type="button"
                  onClick={() => onView("news", { source: s.key })}
                  className="flex w-full items-center justify-between border-b border-slate-100 px-4 py-2.5 text-left last:border-b-0 hover:bg-slate-50"
                >
                  <SourceBadge sourceKey={s.key} label={s.label} />
                  <div className="text-right">
                    <div className="text-[14px] font-medium text-slate-900 tnum">{s.total.toLocaleString("th-TH")}</div>
                    <div className="text-[11px] text-slate-500">ล่าสุด {thaiDate(s.newest)}</div>
                  </div>
                </button>
              ))}
            </Card>
          </div>
        </div>
      </div>
      <NewsDrawer user={user} itemId={open} onClose={() => setOpen(null)} onChanged={load} onToast={onToast} />
    </Page>
  );
};
