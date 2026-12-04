import React, { useCallback, useEffect, useState } from "react";
import { AlertTriangle, FolderCog, RefreshCw } from "lucide-react";
import { AuthUser } from "../../api";
import { DeskGroup, ImportRun, SourceAdmin, desk, thaiDate } from "../api";
import { GroupManagerPanel } from "../GroupSelect";
import { Card, ErrorNote, GroupBadge, Loading, Page, SourceBadge } from "../ui";

const RUN_WORD: Record<string, { text: string; tone: string }> = {
  done: { text: "สำเร็จ", tone: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  partial: { text: "สำเร็จบางส่วน", tone: "bg-amber-50 text-amber-800 border-amber-200" },
  failed: { text: "ไม่สำเร็จ", tone: "bg-rose-50 text-rose-800 border-rose-200" },
  running: { text: "กำลังนำเข้า", tone: "bg-sky-50 text-sky-800 border-sky-200" },
};

const Switch: React.FC<{ checked: boolean; onChange: (v: boolean) => void; label: string }> = ({ checked, onChange, label }) => (
  <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] text-slate-700">
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onChange(!checked)}
      className={`relative h-5 w-9 rounded-full transition ${checked ? "bg-[#0F6CBD]" : "bg-slate-300"}`}
    >
      <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition ${checked ? "left-[18px]" : "left-0.5"}`} />
    </button>
    {label}
  </label>
);

export const SourcesPage: React.FC<{ user: AuthUser; onToast: (t: string) => void }> = ({ user, onToast }) => {
  const [sources, setSources] = useState<SourceAdmin[] | null>(null);
  const [groups, setGroups] = useState<DeskGroup[]>([]);
  const [manageGroups, setManageGroups] = useState(false);
  const [runs, setRuns] = useState<ImportRun[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openRun, setOpenRun] = useState<string | null>(null);

  const load = useCallback(() => {
    desk.sources(user).then(setSources).catch((e) => setError(e instanceof Error ? e.message : "โหลดไม่ได้"));
    desk.groups(user, "news").then(setGroups).catch(() => setGroups([]));
    desk.imports(user).then(setRuns).catch(() => setRuns([]));
  }, [user]);
  useEffect(load, [load]);

  const runImport = async (key: string) => {
    setBusy(key);
    try {
      const r = await desk.importSource(user, key);
      onToast(r.message);
      load();
    } catch (e) {
      onToast(e instanceof Error ? e.message : "นำเข้าไม่สำเร็จ");
    } finally {
      setBusy(null);
    }
  };
  const patch = async (key: string, body: { enabled?: boolean; auto_daily?: boolean; group_id?: number }) => {
    try {
      await desk.patchSource(user, key, body);
      onToast("บันทึกแล้ว");
    } catch (e) {
      onToast(e instanceof Error ? e.message : "บันทึกไม่สำเร็จ");
    }
    load();
  };
  const importable = (sources || []).filter((s) => s.importable);
  const scheduleHours = importable.find((s) => s.auto_import_hours)?.auto_import_hours ?? 24;
  const nextAuto = importable.find((s) => s.next_auto_import_at)?.next_auto_import_at ?? null;
  const nextText = nextAuto ? ` (รอบถัดไป ${thaiDate(nextAuto, true)})` : "";
  // one source after another, so the busy flag always names the source that is running
  const importInOrder = (keys: string[]) => keys.reduce<Promise<void>>((done, key) => done.then(() => runImport(key)), Promise.resolve());

  return (
    <Page
      title="แหล่งข่าวและการนำเข้า"
      hint={`ระบบนำข่าวจากแต่ละแหล่งเข้ามาเองทุก ${scheduleHours} ชั่วโมง${nextText}`}
      actions={
        <>
          <button type="button" className="f-btn" onClick={() => setManageGroups((v) => !v)}>
            <FolderCog className="h-4 w-4" /> จัดการกลุ่มคลังข่าว
          </button>
          <button
            type="button"
            className="f-btn-primary"
            disabled={!!busy}
            onClick={() => void importInOrder(importable.filter((x) => x.enabled).map((s) => s.key))}
          >
            <RefreshCw className="h-4 w-4" /> นำเข้าทุกแหล่งตอนนี้
          </button>
        </>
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
      <ErrorNote text={error} />
      {!sources && <Loading />}
      <div className="grid gap-4 md:grid-cols-2">
        {importable.map((s) => {
          const last = s.last_run ? RUN_WORD[s.last_run.status] : null;
          return (
            <Card key={s.key} className={`p-5 ${s.enabled ? "" : "opacity-70"}`}>
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <SourceBadge sourceKey={s.key} label={s.label} />
                    {s.group_name && <GroupBadge name={s.group_name} color={s.group_color} />}
                  </div>
                  <p className="mt-2 text-[13px] text-slate-600">{s.description}</p>
                </div>
                <div className="text-right">
                  <div className="text-[22px] font-semibold text-slate-900 tnum">{s.total.toLocaleString("th-TH")}</div>
                  <div className="text-[12px] text-slate-500">ข่าวในระบบ</div>
                </div>
              </div>
              {s.folder_found === false && (
                <div className="mt-3 flex gap-2 rounded-lg bg-rose-50 px-3 py-2 text-[13px] text-rose-800">
                  <AlertTriangle className="h-4 w-4 shrink-0" /> ไม่พบโฟลเดอร์ข้อมูลของแหล่งนี้ ตรวจว่าวางโฟลเดอร์ไว้ข้างโปรเจกต์
                </div>
              )}
              <div className="mt-3 grid grid-cols-2 gap-2 text-[13px] text-slate-600">
                <div>ข่าวล่าสุด: <span className="text-slate-900">{thaiDate(s.newest)}</span></div>
                <div>รอตรวจ: <span className="text-slate-900">{s.waiting}</span></div>
                <div>นำเข้าครั้งล่าสุด: <span className="text-slate-900">{thaiDate(s.last_imported_at, true)}</span></div>
                <div>ไฟล์ที่พบ: <span className="text-slate-900">{s.files_available ?? 0}</span></div>
                <div className="col-span-2">
                  รอบอัตโนมัติถัดไป:{" "}
                  <span className="text-slate-900">
                    {s.enabled && s.auto_daily && s.next_auto_import_at ? thaiDate(s.next_auto_import_at, true) : "ปิดการนำเข้าอัตโนมัติ"}
                  </span>
                </div>
              </div>
              {s.last_run && last && (
                <div className="mt-2 text-[13px]">
                  <span className={`mr-2 inline-flex rounded-full border px-2 py-0.5 text-[12px] ${last.tone}`}>{last.text}</span>
                  <span className="text-slate-600">{s.last_run.message}</span>
                </div>
              )}
              <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-slate-100 pt-3">
                <Switch checked={s.enabled} onChange={(v) => void patch(s.key, { enabled: v })} label="เปิดใช้แหล่งนี้" />
                <Switch checked={s.auto_daily} onChange={(v) => void patch(s.key, { auto_daily: v })} label="นำเข้าเองทุกวัน" />
                {groups.length > 0 && (
                  <select
                    aria-label={`กลุ่มของแหล่ง ${s.label}`}
                    className="f-select !py-1 !text-[12px]"
                    value={s.group_id ?? ""}
                    onChange={(e) => void patch(s.key, { group_id: Number(e.target.value) })}
                  >
                    {groups.map((g) => (
                      <option key={g.group_id} value={g.group_id}>{g.name}</option>
                    ))}
                  </select>
                )}
                <button type="button" className="f-btn ml-auto" disabled={!!busy || !s.enabled} onClick={() => void runImport(s.key)}>
                  {busy === s.key ? "กำลังนำเข้า…" : "นำเข้าตอนนี้"}
                </button>
              </div>
            </Card>
          );
        })}
      </div>

      <h2 className="mb-2 mt-8 text-[16px] font-semibold text-slate-900">ประวัติการนำเข้า</h2>
      <Card>
        {runs.length === 0 && <div className="px-4 py-6 text-[13px] text-slate-500">ยังไม่มีการนำเข้า</div>}
        {runs.map((r) => {
          const w = RUN_WORD[r.status] || RUN_WORD.running;
          return (
            <div key={r.run_id} className="border-b border-slate-100 px-4 py-3 last:border-b-0">
              <div className="flex flex-wrap items-center gap-3 text-[13px]">
                <span className="w-36 text-slate-500">{thaiDate(r.started_at, true)}</span>
                <SourceBadge sourceKey={r.source_key} label={r.source_label} />
                <span className={`inline-flex rounded-full border px-2 py-0.5 text-[12px] ${w.tone}`}>{w.text}</span>
                <span className="flex-1 text-slate-700">{r.message}</span>
                <span className="text-[12px] text-slate-500">โดย {r.started_by}</span>
                {r.problems.length > 0 && (
                  <button type="button" className="text-[13px] text-[#0F6CBD] hover:underline" onClick={() => setOpenRun(openRun === r.run_id ? null : r.run_id)}>
                    {openRun === r.run_id ? "ซ่อนปัญหา" : `ดูปัญหา ${r.problems.length}`}
                  </button>
                )}
              </div>
              {openRun === r.run_id && (
                <ul className="mt-2 space-y-1 rounded-lg bg-slate-50 p-3 text-[13px] text-slate-700">
                  {r.problems.map((p) => (
                    <li key={p.id}><span className="text-slate-500">{p.file}</span> — {p.reason}</li>
                  ))}
                </ul>
              )}
            </div>
          );
        })}
      </Card>
    </Page>
  );
};
