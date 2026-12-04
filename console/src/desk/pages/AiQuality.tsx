import React, { useCallback, useEffect, useState } from "react";
import { Bot } from "lucide-react";
import { AuthUser } from "../../api";
import { AiOverview, AiResult, Instructions, desk, thaiDate, attempt } from "../api";
import { Card, Empty, ErrorNote, Loading, Page, SourceBadge, Stat } from "../ui";

const VERDICTS: { key: "good" | "needs_fix" | "wrong"; label: string; tone: string }[] = [
  { key: "good", label: "ใช้ได้ดี", tone: "border-emerald-300 bg-emerald-50 text-emerald-800" },
  { key: "needs_fix", label: "ต้องแก้บางส่วน", tone: "border-amber-300 bg-amber-50 text-amber-800" },
  { key: "wrong", label: "ผิด", tone: "border-rose-300 bg-rose-50 text-rose-800" },
];
const pct = (n: number, d: number) => (d ? `${Math.round((n * 100) / d)}%` : "—");

function formatLastRunSummary(lastResult?: AiOverview["job"]["last_result"]): string {
  if (!lastResult) return "";
  if (lastResult.error) return lastResult.error;
  const stoppedNote = lastResult.stopped ? " (หยุดก่อนครบ)" : "";
  const failedNote = lastResult.failed ? ` • ไม่สำเร็จ ${lastResult.failed} ข่าว` : "";
  return `รอบล่าสุด${stoppedNote}: AI สรุป ${lastResult.ai ?? 0} ข่าว • สรุปอย่างง่าย ${lastResult.basic ?? 0} ข่าว${failedNote}`;
}

export const AiQualityPage: React.FC<{ user: AuthUser; onToast: (t: string) => void }> = ({ user, onToast }) => {
  const isAdmin = user.role === "admin";
  const [ov, setOv] = useState<AiOverview | null>(null);
  const [results, setResults] = useState<AiResult[] | null>(null);
  const [filter, setFilter] = useState("unrated");
  const [instr, setInstr] = useState<Instructions[]>([]);
  const [draft, setDraft] = useState("");
  const [draftNote, setDraftNote] = useState("");
  const [batch, setBatch] = useState(10);
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    desk.aiOverview(user).then(setOv).catch((e) => setError(e instanceof Error ? e.message : "โหลดไม่ได้"));
    desk.aiResults(user, filter).then(setResults).catch(() => setResults([]));
    desk.instructions(user).then((rows) => {
      setInstr(rows);
      const active = rows.find((r) => r.is_active);
      if (active) setDraft((d) => d || active.instructions);
    }).catch(() => undefined);
  }, [user, filter]);
  useEffect(load, [load]);

  useEffect(() => {
    if (!ov?.job?.running) return;
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, [ov?.job?.running, load]);

  const verdict = (r: AiResult, v: string) =>
    attempt(async () => {
      await desk.aiVerdict(user, r.result_id, v, notes[r.result_id] || "");
      onToast("บันทึกคะแนนแล้ว");
      load();
    }, onToast);
  const cur = ov?.current;
  const rated = cur ? cur.good + cur.needs_fix + cur.wrong : 0;
  const active = instr.find((i) => i.is_active);
  const lastRunSummary = formatLastRunSummary(ov?.job?.last_result);

  return (
    <Page title="ผลสรุปของ AI" hint="AI อ่านข่าวแล้วสรุปประเด็นและโอกาสทางธุรกิจ ช่วยกันให้คะแนนเพื่อปรับคำสั่งให้ AI ทำได้ดีขึ้น">
      <ErrorNote text={error} />
      {!ov && <Loading />}
      {ov && (
        <>
          <Card className={`mb-4 flex flex-wrap items-center gap-3 px-4 py-3 ${ov.engine.connected ? "" : "border-amber-300 bg-amber-50"}`}>
            <Bot className="h-5 w-5 text-slate-600" />
            <div className="flex-1 text-[14px] text-slate-800">
              {ov.engine.connected ? <>เชื่อม {ov.engine.name} แล้ว</> : <>ยังไม่ได้เชื่อม AI ระบบจึงใช้สรุปอย่างง่ายไปก่อน (ผู้ดูแลเปิด AI ในเครื่องได้)</>}
              <span className="ml-2 text-slate-500">• ใช้ชุดคำสั่งที่ {ov.active_version} • ยังไม่ได้สรุป {ov.not_analysed} ข่าว</span>
            </div>
            {isAdmin && (
              <div className="flex items-center gap-2">
                <select className="f-select" value={batch} onChange={(e) => setBatch(Number(e.target.value))}>
                  {[10, 20, 50].map((n) => <option key={n} value={n}>{n} ข่าว</option>)}
                </select>
                <button
                  type="button"
                  className="f-btn-primary"
                  disabled={!!ov.job?.running || ov.not_analysed === 0}
                  onClick={() =>
                    void attempt(async () => {
                      const r = await desk.aiRun(user, batch);
                      onToast(r.message);
                      load();
                    }, onToast)
                  }
                >
                  {ov.job?.running ? "กำลังสรุป…" : "ให้ AI สรุปข่าวใหม่"}
                </button>
                {ov.job?.running && (
                  <button
                    type="button"
                    className="f-btn"
                    disabled={!!ov.job.stop}
                    onClick={() =>
                      void attempt(async () => {
                        const r = await desk.aiStop(user);
                        onToast(r.message);
                        load();
                      }, onToast)
                    }
                  >
                    {ov.job.stop ? "กำลังหยุด…" : "หยุด"}
                  </button>
                )}
              </div>
            )}
            {ov.job?.running && (
              <div className="w-full">
                <div className="mb-1 text-[13px] text-slate-600">
                  สรุปแล้ว {ov.job.done ?? 0} จาก {ov.job.total ?? ov.job.limit ?? 0} ข่าว
                  {ov.engine.connected && " • AI ในเครื่องใช้เวลาประมาณ 20-60 วินาทีต่อข่าว"}
                </div>
                <div className="h-2 overflow-hidden rounded-full bg-slate-200">
                  <div
                    className="h-full rounded-full bg-blue-600 transition-all"
                    style={{ width: `${ov.job.total ? Math.round(((ov.job.done ?? 0) / ov.job.total) * 100) : 0}%` }}
                  />
                </div>
              </div>
            )}
            {!ov.job?.running && lastRunSummary && (
              <div className="w-full text-[13px] text-slate-600">{lastRunSummary}</div>
            )}
          </Card>

          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <Stat label="สรุปแล้ว (ชุดคำสั่งนี้)" value={cur?.analysed ?? 0} note={cur ? `โดย AI ${cur.by_ai} ข่าว` : undefined} />
            <Stat label="ใช้ได้ดี" value={pct(cur?.good ?? 0, rated)} note={`${cur?.good ?? 0} ข่าว`} />
            <Stat label="ต้องแก้บางส่วน" value={pct(cur?.needs_fix ?? 0, rated)} note={`${cur?.needs_fix ?? 0} ข่าว`} />
            <Stat label="ผิด" value={pct(cur?.wrong ?? 0, rated)} note={`${cur?.wrong ?? 0} ข่าว`} />
            <Stat label="เวลาเฉลี่ยต่อข่าว" value={cur?.avg_seconds ? `${cur.avg_seconds} วิ` : "—"} note={`ยังไม่ให้คะแนน ${cur?.unrated ?? 0}`} />
          </div>

          {ov.by_version.length > 1 && (
            <Card className="mt-4 overflow-hidden">
              <div className="border-b border-slate-100 px-4 py-2.5 text-[14px] font-semibold text-slate-900">เทียบชุดคำสั่ง</div>
              <table className="w-full text-[13px]">
                <thead className="bg-slate-50 text-slate-600">
                  <tr><th className="px-4 py-2 text-left font-medium">ชุดคำสั่ง</th><th className="px-4 py-2 text-right font-medium">สรุปแล้ว</th><th className="px-4 py-2 text-right font-medium">ใช้ได้ดี</th><th className="px-4 py-2 text-right font-medium">ต้องแก้</th><th className="px-4 py-2 text-right font-medium">ผิด</th></tr>
                </thead>
                <tbody>
                  {ov.by_version.map((v) => {
                    const r = v.good + v.needs_fix + v.wrong;
                    return (
                      <tr key={v.version} className="border-t border-slate-100">
                        <td className="px-4 py-2">ชุดที่ {v.version}{v.version === ov.active_version && <span className="ml-2 text-[12px] text-[#0F6CBD]">ใช้อยู่</span>}</td>
                        <td className="px-4 py-2 text-right tnum">{v.analysed}</td>
                        <td className="px-4 py-2 text-right tnum">{pct(v.good, r)}</td>
                        <td className="px-4 py-2 text-right tnum">{pct(v.needs_fix, r)}</td>
                        <td className="px-4 py-2 text-right tnum">{pct(v.wrong, r)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </Card>
          )}
        </>
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-5">
        <div className="lg:col-span-3">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-[16px] font-semibold text-slate-900">ผลสรุปล่าสุด</h2>
            <select className="f-select" value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="unrated">ยังไม่ให้คะแนน</option>
              <option value="">ทั้งหมด</option>
              <option value="needs_fix">ต้องแก้บางส่วน</option>
              <option value="wrong">ผิด</option>
              <option value="good">ใช้ได้ดี</option>
            </select>
          </div>
          {!results && <Loading />}
          {results?.length === 0 && <Empty title="ไม่มีรายการ" hint={filter === "unrated" ? "ให้คะแนนครบแล้ว" : undefined} />}
          <div className="space-y-3">
            {results?.map((r) => (
              <Card key={r.result_id} className="p-4">
                <div className="flex flex-wrap items-center gap-2 text-[12px] text-slate-500">
                  {r.source_label && <SourceBadge sourceKey={r.source_key || "manual"} label={r.source_label} />}
                  <span>{thaiDate(r.created_at, true)}</span>
                  <span>• ชุดคำสั่งที่ {r.instructions_version}</span>
                  <span>• {r.engine}</span>
                </div>
                <div className="mt-1 text-[14px] font-medium text-slate-900">{r.title}</div>
                <div className="mt-2 rounded-lg bg-slate-50 p-3 text-[13px] leading-relaxed text-slate-800">
                  <div>{r.summary}</div>
                  {r.business_angle && <div className="mt-1.5"><span className="font-medium">โอกาส: </span>{r.business_angle}</div>}
                  {r.suggested_category && r.suggested_category !== r.category && (
                    <div className="mt-1.5 text-amber-800">AI เสนอหมวด “{r.suggested_category}” แต่ข่าวอยู่หมวด “{r.category}”</div>
                  )}
                  {r.problem && <div className="mt-1.5 text-[12px] text-slate-500">{r.problem}</div>}
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  {VERDICTS.map((v) => (
                    <button
                      key={v.key}
                      type="button"
                      onClick={() => void verdict(r, v.key)}
                      className={`rounded-full border px-3 py-1 text-[13px] ${r.verdict === v.key ? v.tone : "border-slate-300 text-slate-700 hover:bg-slate-50"}`}
                    >
                      {v.label}
                    </button>
                  ))}
                  <input
                    className="f-input !w-auto flex-1"
                    placeholder="บอกว่าควรแก้อะไร (ไม่บังคับ)"
                    value={notes[r.result_id] ?? r.verdict_note ?? ""}
                    onChange={(e) => setNotes({ ...notes, [r.result_id]: e.target.value })}
                  />
                </div>
              </Card>
            ))}
          </div>
        </div>

        <div className="lg:col-span-2">
          <h2 className="mb-2 text-[16px] font-semibold text-slate-900">คำสั่งที่ให้ AI</h2>
          <Card className="p-4">
            <p className="text-[13px] text-slate-600">
              {isAdmin ? "แก้คำสั่งแล้วบันทึกเป็นชุดใหม่ จากนั้นให้ AI สรุปข่าวใหม่ แล้วเทียบคะแนนกับชุดเดิม" : "เฉพาะผู้ดูแลระบบแก้คำสั่งได้"}
            </p>
            <textarea className="f-input mt-2 font-[inherit]" rows={11} value={draft} onChange={(e) => setDraft(e.target.value)} disabled={!isAdmin} />
            {isAdmin && (
              <>
                <input className="f-input mt-2" placeholder="แก้อะไรไป เช่น ให้สรุปสั้นลง" value={draftNote} onChange={(e) => setDraftNote(e.target.value)} />
                <button
                  type="button"
                  className="f-btn-primary mt-2"
                  disabled={!draft.trim() || draft === active?.instructions}
                  onClick={() =>
                    void attempt(async () => {
                      const r = await desk.saveInstructions(user, draft, draftNote);
                      onToast(`บันทึกเป็นชุดคำสั่งที่ ${r.version} และเริ่มใช้แล้ว`);
                      setDraftNote("");
                      load();
                    }, onToast)
                  }
                >
                  บันทึกเป็นชุดใหม่
                </button>
              </>
            )}
            <div className="mt-4 border-t border-slate-100 pt-3">
              <div className="text-[13px] font-medium text-slate-800">ชุดคำสั่งทั้งหมด</div>
              <ul className="mt-2 space-y-2">
                {instr.map((i) => (
                  <li key={i.version} className="flex items-center justify-between gap-2 text-[13px]">
                    <div>
                      <span className="text-slate-900">ชุดที่ {i.version}</span>
                      {i.note && <span className="text-slate-500"> — {i.note}</span>}
                      <div className="text-[12px] text-slate-500">{thaiDate(i.created_at, true)} โดย {i.created_by}</div>
                    </div>
                    {i.is_active ? (
                      <span className="text-[12px] text-[#0F6CBD]">ใช้อยู่</span>
                    ) : (
                      isAdmin && (
                        <button
                          type="button"
                          className="f-btn f-btn-sm"
                          onClick={() =>
                            void attempt(async () => {
                              await desk.useInstructions(user, i.version);
                              setDraft(i.instructions);
                              onToast(`กลับไปใช้ชุดที่ ${i.version}`);
                              load();
                            }, onToast)
                          }
                        >
                          ใช้ชุดนี้
                        </button>
                      )
                    )}
                  </li>
                ))}
              </ul>
            </div>
          </Card>
        </div>
      </div>
    </Page>
  );
};
