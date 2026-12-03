import React, { useCallback, useEffect, useState } from "react";
import { ExternalLink, RefreshCw } from "lucide-react";
import { AuthUser, SourceRow, apiFetch, fetchSources, patchSource, runCollector, shortTime } from "../api";
import { AutoPill, EmptyState, Notice, OriginBadge, OverflowMenu, OwnerBadge, SourceUrlLink, StatusPill, cx, toneForStatus, useOwnerOptions } from "../components/FoundryUI";
import { statusTh } from "../constants";
import { useStudio } from "../components/StudioContext";

interface LinkItem {
  name: string;
  url: string;
}

interface Pipeline {
  id: string;
  label: string;
  summary: string;
  hub_name: string;
  hub_url: string;
  extra_hubs: LinkItem[];
  active: LinkItem[];
}

const sourceUrl = (s: SourceRow): string | null => {
  const cfg = (s.config_json ?? {}) as Record<string, unknown>;
  const cand = [s.url, s.endpoint, cfg.url, cfg.feed_url, cfg.base_url, cfg.link].find((v) => typeof v === "string" && v.startsWith("http"));
  return (cand as string | undefined) ?? null;
};

export const SourcesPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const { openOwner } = useStudio();
  const [pipes, setPipes] = useState<Pipeline[]>([]);
  const [activeId, setActiveId] = useState("gov");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [sources, setSources] = useState<SourceRow[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [ownerVersion, setOwnerVersion] = useState(0);
  const owners = useOwnerOptions(actor, ownerVersion);
  const isAdmin = actor.role === "admin";

  const loadSources = useCallback(async () => {
    try {
      setSources(await fetchSources(actor));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดแหล่งข้อมูลไม่สำเร็จ");
    }
  }, [actor]);

  useEffect(() => {
    const load = async () => {
      try {
        const res = await apiFetch<{ pipelines: Pipeline[] }>("/v1/source-catalog", actor);
        setPipes(res.pipelines);
        if (res.pipelines[0]) setActiveId(res.pipelines[0].id);
      } catch (e: unknown) {
        setError(e instanceof Error ? e.message : "โหลดแหล่งข่าวไม่สำเร็จ");
      }
    };
    void load();
    void loadSources();
  }, [actor, loadSources]);

  const act = async (s: SourceRow, action: "test" | "approve" | "activate" | "run") => {
    setBusy(`${action}-${s.source_id}`);
    setError(null);
    setNotice(null);
    try {
      if (action === "run") {
        await runCollector(actor, s.source_id);
        setNotice(`สั่งรันตัวดึง ${s.source_id} แล้ว`);
      } else {
        await apiFetch(`/v1/sources/${encodeURIComponent(s.source_id)}/${action}`, actor, { method: "POST" });
        setNotice(`${action} ${s.source_id} สำเร็จ`);
      }
      await loadSources();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "ทำรายการไม่สำเร็จ");
    } finally {
      setBusy(null);
    }
  };

  const reassign = async (s: SourceRow, ownerId: string | null) => {
    setError(null);
    try {
      await patchSource(actor, s.source_id, { owner_id: ownerId });
      setOwnerVersion((v) => v + 1);
      await loadSources();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "เปลี่ยนเจ้าของไม่สำเร็จ");
    }
  };

  const current = pipes.find((p) => p.id === activeId) ?? pipes[0];

  return (
    <div className="space-y-6">
      {error && <Notice tone="error">{error}</Notice>}
      {notice && <Notice tone="success" onClose={() => setNotice(null)}>{notice}</Notice>}

      {/* (a) live DB sources */}
      <section className="f-card overflow-hidden" data-testid="configured-sources">
        <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
          <div>
            <h3 className="text-[14px] font-semibold text-slate-900">แหล่งข้อมูลที่ระบบดึงให้อัตโนมัติ</h3>
            <p className="text-[12px] text-slate-500">ลิงก์ต้นทางจริงของทุกแหล่ง พร้อมเจ้าของข้อมูล และจำนวนข้อมูลที่ดึงมาได้ — กดลิงก์เพื่อเปิดเว็บต้นทาง</p>
          </div>
          <div className="flex items-center gap-2">
            <AutoPill>ดึงอัตโนมัติตามรอบ</AutoPill>
            <button type="button" className="f-btn f-btn-sm" onClick={() => void loadSources()} aria-label="รีเฟรช">
              <RefreshCw className="h-3 w-3" /> รีเฟรช
            </button>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-left">
            <thead>
              <tr>
                <th className="f-th">แหล่งข้อมูลและลิงก์ต้นทาง</th>
                <th className="f-th">ประเภท</th>
                <th className="f-th">เจ้าของข้อมูล</th>
                <th className="f-th">ดึงล่าสุด</th>
                <th className="f-th text-right">จำนวนที่ได้</th>
                <th className="f-th">สถานะ</th>
                <th className="f-th" />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {sources.map((s) => (
                <tr key={s.source_id} data-testid={`source-row-${s.source_id}`} className="hover:bg-[#FAFBFD]">
                  <td className="f-td">
                    <div className="font-medium">{s.name}</div>
                    <div className="pt-1">
                      {sourceUrl(s) ? <SourceUrlLink url={sourceUrl(s)} kind="original" /> : <span className="text-[11px] text-slate-400">ไม่มีลิงก์ภายนอก</span>}
                    </div>
                  </td>
                  <td className="f-td"><OriginBadge origin={s.data_origin || "online"} /></td>
                  <td className="f-td">
                    <OwnerBadge ownerId={s.owner_id} ownerName={s.owner_name} canEdit={isAdmin} owners={owners} onOpen={openOwner} onReassign={(id) => reassign(s, id)} />
                  </td>
                  <td className="f-td text-[12px]">
                    <div>{shortTime(s.last_run_at)}</div>
                    <div className="text-[10px] text-slate-400">ดึงอัตโนมัติ</div>
                  </td>
                  <td className="f-td text-right font-mono tabular-nums">{s.record_count ?? 0}</td>
                  <td className="f-td"><StatusPill tone={toneForStatus(s.status)}>{statusTh(s.status)}</StatusPill></td>
                  <td className="f-td">
                    {isAdmin && (
                      <div className="flex justify-end">
                        <OverflowMenu
                          testId={`source-menu-${s.source_id}`}
                          label="ตัวเลือกเพิ่มเติม (ทำเองเมื่อจำเป็น)"
                          items={[
                            ...(["draft", "tested"].includes(s.status)
                              ? [{ label: "ทดสอบแหล่งนี้", hint: "Manual", disabled: busy === `test-${s.source_id}`, onClick: () => void act(s, "test") }]
                              : []),
                            ...(s.status === "tested"
                              ? [{ label: "อนุมัติ", hint: "Manual", disabled: busy === `approve-${s.source_id}`, onClick: () => void act(s, "approve") }]
                              : []),
                            ...(s.status === "approved"
                              ? [{ label: "เปิดใช้งาน", hint: "Manual", disabled: busy === `activate-${s.source_id}`, onClick: () => void act(s, "activate") }]
                              : []),
                            { label: "ดึงข้อมูลตอนนี้", hint: "Manual · ระบบดึงอัตโนมัติอยู่แล้ว", disabled: busy === `run-${s.source_id}`, onClick: () => void act(s, "run") },
                          ]}
                        />
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {sources.length === 0 && <div className="p-4"><EmptyState>ยังไม่มีแหล่งข้อมูลที่ตั้งค่าไว้</EmptyState></div>}
      </section>

      {/* (b) curated catalog hubs */}
      <div>
        <h3 className="text-[14px] font-semibold text-slate-900">แหล่งข่าวที่คัดไว้ให้ระบบเฝ้า (4 สาย)</h3>
        <p className="text-[12px] text-slate-500">สี่สายที่เปิดติดตามอยู่แล้ว ไม่ใช่เว็บข่าวทั่วไปแบบไม่เจาะจง</p>
      </div>

      <div className="flex flex-wrap gap-2">
        {pipes.map((p) => (
          <button
            key={p.id}
            type="button"
            data-testid={`source-tab-${p.id}`}
            onClick={() => setActiveId(p.id)}
            className={cx(
              "rounded-full border px-4 py-1.5 text-[13px] font-medium",
              current?.id === p.id ? "border-[#0F6CBD] bg-[#EBF3FC] text-[#0F6CBD]" : "border-line bg-white text-slate-700 hover:bg-slate-50"
            )}
          >
            {p.label}
          </button>
        ))}
      </div>

      {current && (
        <section className="space-y-4" data-testid="active-sources">
          <div className="f-card-pad">
            <div className="text-[12px] text-slate-500">หน้าสรุปของสายนี้</div>
            <a className="inline-flex items-center gap-1 text-[16px] font-semibold text-[#0F6CBD] hover:underline" href={current.hub_url} target="_blank" rel="noopener noreferrer">
              {current.hub_name}
              <ExternalLink className="h-3.5 w-3.5" />
            </a>
            <p className="mt-2 text-[13px] text-slate-600">{current.summary}</p>
            {current.extra_hubs.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-3 text-[13px]">
                {current.extra_hubs.map((h) => (
                  <a key={h.url} className="inline-flex items-center gap-1 text-[#0F6CBD] hover:underline" href={h.url} target="_blank" rel="noopener noreferrer">
                    {h.name}
                    <ExternalLink className="h-3 w-3" />
                  </a>
                ))}
              </div>
            )}
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {current.active.map((item) => (
              <a
                key={item.url}
                href={item.url}
                target="_blank"
                rel="noopener noreferrer"
                className="f-card-pad block hover:border-[#0F6CBD]"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="font-medium text-slate-900">{item.name}</div>
                  <OriginBadge origin="online" compact />
                </div>
                <div className="mt-1 break-all text-[12px] text-[#0F6CBD] underline decoration-[#B4D6FA]">{item.url}</div>
                <div className="mt-2 text-[11px] font-semibold text-[#107C41]">ระบบเฝ้าให้อัตโนมัติ · คลิกเปิดเว็บต้นทาง</div>
              </a>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};
