import React, { useCallback, useEffect, useState } from "react";
import { AuthUser } from "../../api";
import { CATEGORIES, DeskGroup, NewsCard, NewsDetail, desk, thaiDate } from "../api";
import { Card, Empty, ErrorNote, Loading, Page, SourceBadge } from "../ui";

const TABS: { key: string; label: string }[] = [
  { key: "waiting", label: "รอตรวจ" },
  { key: "corrected", label: "แก้ไขแล้ว" },
  { key: "confirmed", label: "ยืนยันแล้ว" },
  { key: "rejected", label: "ตัดออก" },
];

export const ReviewPage: React.FC<{ user: AuthUser; onToast: (t: string) => void; onCount: (n: number) => void }> = ({ user, onToast, onCount }) => {
  const [state, setState] = useState("waiting");
  const [list, setList] = useState<NewsCard[] | null>(null);
  const [groups, setGroups] = useState<DeskGroup[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [current, setCurrent] = useState<NewsDetail | null>(null);
  const [form, setForm] = useState({ title: "", summary: "", category: "", group_id: "" as number | "", agency: "", tags: "" });
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const r = await desk.reviewList(user, state);
      setList(r.items);
      setCounts(r.counts);
      onCount(r.counts.waiting || 0);
      return r.items;
    } catch (e) {
      setError(e instanceof Error ? e.message : "โหลดไม่ได้");
      return [];
    }
  }, [user, state, onCount]);

  const pick = useCallback(
    async (id: string) => {
      const d = await desk.detail(user, id);
      setCurrent(d);
      setForm({ title: d.title, summary: d.summary, category: d.category, group_id: d.group_id ?? "", agency: d.agency || "", tags: d.tags.join(", ") });
      setNote("");
    },
    [user]
  );

  useEffect(() => {
    desk.groups(user, "news").then(setGroups).catch(() => setGroups([]));
  }, [user]);

  useEffect(() => {
    setCurrent(null);
    void load().then((items) => items[0] && void pick(items[0].item_id));
  }, [load, pick]);

  const decide = async (action: "confirm" | "correct" | "reject") => {
    if (!current) return;
    setBusy(true);
    setError(null);
    try {
      const changes =
        action === "correct"
          ? {
              title: form.title,
              summary: form.summary,
              category: form.category,
              ...(form.group_id ? { group_id: Number(form.group_id) } : {}),
              agency: form.agency.trim(),
              tags: form.tags.split(",").map((t) => t.trim()).filter(Boolean),
            }
          : undefined;
      const r = await desk.review(user, current.item_id, { action, changes, note });
      onToast(r.message);
      const items = await load();
      const next = items.find((i) => i.item_id !== current.item_id);
      if (next) await pick(next.item_id);
      else setCurrent(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "บันทึกไม่ได้");
    } finally {
      setBusy(false);
    }
  };

  const changed =
    current &&
    (form.title !== current.title ||
      form.summary !== current.summary ||
      form.category !== current.category ||
      form.group_id !== (current.group_id ?? "") ||
      form.agency !== (current.agency || "") ||
      form.tags !== current.tags.join(", "));

  return (
    <Page title="ตรวจข้อมูล" hint="ดูว่าข้อมูลที่ระบบจัดให้ถูกต้องไหม ถ้าถูกกดยืนยัน ถ้าไม่ถูกให้แก้แล้วบันทึก">
      <div className="mb-4 flex gap-1 border-b border-slate-200">
        {TABS.map((t) => (
          <button key={t.key} type="button" onClick={() => setState(t.key)} className={`f-tab ${state === t.key ? "f-tab-active" : ""}`}>
            {t.label} <span className="text-slate-400">{counts[t.key] ?? 0}</span>
          </button>
        ))}
      </div>
      <ErrorNote text={error} />
      {!list && <Loading />}
      {list?.length === 0 && <Empty title={state === "waiting" ? "ไม่มีข่าวรอตรวจ" : "ยังไม่มีรายการ"} hint={state === "waiting" ? "เยี่ยม ตรวจครบแล้ว" : undefined} />}
      {list && list.length > 0 && (
        <div className="grid gap-4 lg:grid-cols-5">
          <Card className="max-h-[75vh] overflow-y-auto lg:col-span-2">
            {list.map((n) => (
              <button
                key={n.item_id}
                type="button"
                onClick={() => void pick(n.item_id)}
                className={`block w-full border-b border-slate-100 px-4 py-3 text-left last:border-b-0 ${current?.item_id === n.item_id ? "bg-[#EBF3FC]" : "hover:bg-slate-50"}`}
              >
                <div className="flex items-center gap-2 text-[12px] text-slate-500">
                  <SourceBadge sourceKey={n.source_key} label={n.source_label} /> {thaiDate(n.published_at)}
                </div>
                <div className="mt-1 line-clamp-2 text-[14px] font-medium text-slate-900">{n.title}</div>
                {n.review_reason && <div className="mt-1 text-[12px] text-amber-700">เหตุที่ต้องตรวจ: {n.review_reason}</div>}
              </button>
            ))}
          </Card>
          <div className="lg:col-span-3">
            {!current && <Loading />}
            {current && (
              <Card className="p-5">
                {current.review_reason && state === "waiting" && (
                  <div className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-[13px] text-amber-900">เหตุที่ต้องตรวจ: {current.review_reason}</div>
                )}
                <fieldset disabled={busy} className="grid gap-3">
                  <label className="text-[13px] text-slate-700">หัวข้อ<input className="f-input mt-1" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></label>
                  <label className="text-[13px] text-slate-700"><span>สรุป</span><textarea className="f-input mt-1" rows={3} value={form.summary} onChange={(e) => setForm({ ...form, summary: e.target.value })} /></label>
                  <div className="grid gap-3 md:grid-cols-2">
                    <label className="text-[13px] text-slate-700">
                      <span>กลุ่ม / หมวด</span>
                      <select
                        className="f-select mt-1 block w-full"
                        value={form.group_id !== "" ? String(form.group_id) : form.category}
                        onChange={(e) => {
                          const raw = e.target.value;
                          const matched = groups.find((g) => String(g.group_id) === raw);
                          if (matched) {
                            setForm({ ...form, group_id: matched.group_id, category: matched.name });
                          } else {
                            setForm({ ...form, group_id: "", category: raw });
                          }
                        }}
                      >
                        {groups.map((g) => (
                          <option key={g.group_id} value={String(g.group_id)}>{g.name}</option>
                        ))}
                        {!groups.some((g) => g.group_id === form.group_id) && form.category && (
                          <option value={form.category}>{form.category}</option>
                        )}
                        {groups.length === 0 && CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
                      </select>
                    </label>
                    <label className="text-[13px] text-slate-700">หน่วยงานที่เกี่ยวข้อง<input className="f-input mt-1" value={form.agency} onChange={(e) => setForm({ ...form, agency: e.target.value })} placeholder="ไม่ทราบ" /></label>
                  </div>
                  <label className="text-[13px] text-slate-700">คำสำคัญ (คั่นด้วยจุลภาค)<input className="f-input mt-1" value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} /></label>
                  <label className="text-[13px] text-slate-700">หมายเหตุถึงทีม <span className="text-slate-400">(ไม่บังคับ)</span><input className="f-input mt-1" value={note} onChange={(e) => setNote(e.target.value)} /></label>
                </fieldset>
                <div className="mt-4 flex flex-wrap gap-2">
                  <button type="button" className="f-btn-primary" disabled={busy || !!changed} onClick={() => void decide("confirm")} title={changed ? "มีการแก้ไข ให้กดบันทึกการแก้ไขแทน" : ""}>ข้อมูลถูกต้อง ยืนยัน</button>
                  <button type="button" className="f-btn" disabled={busy || !changed} onClick={() => void decide("correct")}>บันทึกการแก้ไข</button>
                  <button type="button" className="f-btn text-rose-700" disabled={busy} onClick={() => void decide("reject")}>ไม่ใช่ข่าวที่ใช้ได้ ตัดออก</button>
                </div>
                <div className="mt-5 border-t border-slate-100 pt-4">
                  <div className="mb-1 flex flex-wrap items-center gap-2 text-[12px] text-slate-500">
                    <SourceBadge sourceKey={current.source_key} label={current.source_label} /> {thaiDate(current.published_at)}
                    {current.url && <a className="text-[#0F6CBD] hover:underline" href={current.url} target="_blank" rel="noreferrer">อ่านต้นฉบับ</a>}
                  </div>
                  <div className="text-[13px] font-semibold text-slate-800">เนื้อหาต้นฉบับ</div>
                  <div className="mt-1 max-h-80 overflow-y-auto whitespace-pre-line text-[14px] leading-7 text-slate-700">{current.body}</div>
                </div>
              </Card>
            )}
          </div>
        </div>
      )}
    </Page>
  );
};
