import React, { useCallback, useEffect, useState } from "react";
import { ExternalLink, FolderCog, Search, Trash2 } from "lucide-react";
import { AuthUser } from "../../api";
import { BackofficeSubject, DeskGroup, desk, attempt } from "../api";
import { GroupManagerPanel, GroupSelect } from "../GroupSelect";
import { Card, Empty, ErrorNote, GroupBadge, Loading, Page } from "../ui";

export const BackofficePage: React.FC<{ user: AuthUser; onToast: (t: string) => void }> = ({ user, onToast }) => {
  const [groups, setGroups] = useState<DeskGroup[]>([]);
  const [subjects, setSubjects] = useState<BackofficeSubject[] | null>(null);
  const [filterGroupId, setFilterGroupId] = useState<number | undefined>(undefined);
  const [typedQ, setTypedQ] = useState("");
  const [q, setQ] = useState("");
  const [manageGroups, setManageGroups] = useState(false);

  const [name, setName] = useState("");
  const [groupId, setGroupId] = useState<number | "">("");
  const [detail, setDetail] = useState("");
  const [refUrl, setRefUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await desk.backofficeSubjects(user, { group_id: filterGroupId, q: q || undefined });
      setGroups(res.groups);
      setSubjects(res.subjects);
      setGroupId((prev) => {
        if (prev && res.groups.some((g) => g.group_id === prev)) return prev;
        return (res.groups.find((g) => !g.is_default) ?? res.groups[0])?.group_id ?? "";
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "โหลดข้อมูลหลังบ้านไม่สำเร็จ");
    }
  }, [user, filterGroupId, q]);

  useEffect(() => {
    void load();
  }, [load]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setError("กรุณาใส่ชื่อเรื่องหรือหน่วยงาน");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await desk.createBackofficeSubject(user, {
        name: name.trim(),
        group_id: groupId ? Number(groupId) : undefined,
        detail: detail.trim(),
        ref_url: refUrl.trim() || undefined,
      });
      setName("");
      setDetail("");
      setRefUrl("");
      onToast("เพิ่มข้อมูลหลังบ้านแล้ว");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "บันทึกไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Page
      title="ข้อมูลหลังบ้าน"
      hint="จัดกลุ่มข้อมูลภายใน เช่น พาร์ทเนอร์ หน่วยงานรัฐ ประกาศ/สัญญา ลูกค้า และมาตรฐาน"
      actions={
        <button type="button" className="f-btn" onClick={() => setManageGroups((v) => !v)}>
          <FolderCog className="h-4 w-4" /> จัดการกลุ่มหลังบ้าน
        </button>
      }
    >
      {manageGroups && (
        <GroupManagerPanel
          user={user}
          scope="backoffice"
          groups={groups}
          onChanged={load}
          onToast={onToast}
          onClose={() => setManageGroups(false)}
        />
      )}

      <div className="mb-4 flex flex-wrap items-center gap-2" data-testid="backoffice-group-chips">
        <button
          type="button"
          onClick={() => setFilterGroupId(undefined)}
          className={`rounded-full border px-3 py-1 text-[13px] ${
            filterGroupId === undefined ? "border-[#0F6CBD] bg-[#EBF3FC] font-medium text-[#0F6CBD]" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
          }`}
        >
          ทั้งหมด
        </button>
        {groups.map((g) => {
          const active = filterGroupId === g.group_id;
          return (
            <button
              key={g.group_id}
              type="button"
              data-testid={`backoffice-chip-${g.group_id}`}
              onClick={() => setFilterGroupId(active ? undefined : g.group_id)}
              className={`rounded-full border px-3 py-1 text-[13px] ${
                active ? "border-[#0F6CBD] bg-[#EBF3FC] font-medium text-[#0F6CBD]" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              {g.name} ({g.subject_count})
            </button>
          );
        })}
      </div>

      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="p-5 lg:col-span-2">
          <h2 className="text-[16px] font-semibold text-slate-900">เพิ่มรายการหลังบ้าน</h2>
          <form className="mt-3 space-y-3" onSubmit={(e) => void submit(e)}>
            <label className="block text-[13px] text-slate-700">
              <span>ชื่อเรื่อง / หน่วยงาน</span>
              <input
                data-testid="backoffice-name-input"
                className="f-input mt-1"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="เช่น บริษัท กขค จำกัด หรือ ประกาศจัดซื้อฯ"
                required
              />
            </label>
            <GroupSelect
              user={user}
              scope="backoffice"
              groups={groups}
              value={groupId}
              onChange={setGroupId}
              onGroupsChanged={load}
              onToast={onToast}
              testIdPrefix="backoffice-group"
            />
            <label className="block text-[13px] text-slate-700">
              รายละเอียดสั้น <span className="text-slate-400">(ไม่บังคับ)</span>
              <textarea
                data-testid="backoffice-detail-input"
                className="f-input mt-1"
                rows={2}
                value={detail}
                onChange={(e) => setDetail(e.target.value)}
                placeholder="เช่น ความเชี่ยวชาญ เลขที่สัญญา หรือข้อมูลติดต่อ"
              />
            </label>
            <label className="block text-[13px] text-slate-700">
              ลิงก์อ้างอิง <span className="text-slate-400">(ถ้ามี)</span>
              <input className="f-input mt-1" value={refUrl} onChange={(e) => setRefUrl(e.target.value)} placeholder="https://" />
            </label>
            <ErrorNote text={error} />
            <button type="submit" data-testid="backoffice-submit-btn" className="f-btn-primary w-full justify-center" disabled={busy}>
              {busy ? "กำลังบันทึก…" : "บันทึกข้อมูล"}
            </button>
          </form>
        </Card>

        <div className="lg:col-span-3">
          <form
            className="mb-3 flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              setQ(typedQ.trim());
            }}
          >
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                className="f-input !py-2 !pl-9 !text-[13px]"
                value={typedQ}
                onChange={(e) => setTypedQ(e.target.value)}
                placeholder="ค้นหาชื่อพาร์ทเนอร์ หน่วยงาน ประกาศ หรือมาตรฐาน"
              />
            </div>
            <button type="submit" className="f-btn !px-3 !text-[13px]">ค้นหา</button>
          </form>

          {!subjects && !error && <Loading />}
          {subjects?.length === 0 && (
            <Empty title="ยังไม่มีข้อมูลในกลุ่มนี้" hint="กรอกชื่อและเลือกกลุ่มด้านซ้ายเพื่อเพิ่มรายการใหม่" />
          )}
          {subjects && subjects.length > 0 && (
            <Card>
              {subjects.map((s) => (
                <div key={s.subject_id} className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-3.5 last:border-b-0">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[14px] font-medium text-slate-900">{s.name}</span>
                      <GroupBadge name={s.group_name} color={s.group_color} />
                    </div>
                    {s.detail && <div className="mt-1 text-[13px] text-slate-600">{s.detail}</div>}
                    {s.ref_url && (
                      <a href={s.ref_url} target="_blank" rel="noreferrer" className="mt-1 inline-flex items-center gap-1 text-[12px] text-[#0F6CBD] hover:underline">
                        <ExternalLink className="h-3.5 w-3.5" /> เปิดลิงก์อ้างอิง
                      </a>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <select
                      aria-label={`ย้ายกลุ่มของ ${s.name}`}
                      className="f-select !py-1 !text-[12px]"
                      value={s.group_id}
                      onChange={(e) =>
                        void attempt(async () => {
                          await desk.patchBackofficeSubject(user, s.subject_id, { group_id: Number(e.target.value) });
                          onToast("ย้ายกลุ่มแล้ว");
                          await load();
                        }, onToast)
                      }
                    >
                      {groups.map((g) => (
                        <option key={g.group_id} value={g.group_id}>{g.name}</option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="f-btn !px-2.5 !py-1"
                      aria-label={`ลบ ${s.name}`}
                      onClick={() =>
                        void attempt(async () => {
                          await desk.deleteBackofficeSubject(user, s.subject_id);
                          onToast("ลบรายการแล้ว");
                          await load();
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
