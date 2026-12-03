import React, { useCallback, useEffect, useMemo, useState } from "react";
import { GitMerge, Loader2, RefreshCw, Search } from "lucide-react";
import { AuthUser, EnrichedOpportunity, apiFetch, fetchFusion } from "../../api";
import {
  EmptyState,
  InputSourceStrip,
  KpiTile,
  Notice,
  OriginBadge,
  OwnerBadge,
  StatusPill,
  Tone,
  cx,
} from "../FoundryUI";
import { useStudio } from "../StudioContext";

const TYPES = ["โครงการใหม่", "ต่อโครงการเดิม", "ขายซ้ำ", "สำรวจธุรกิจใหม่"];
const URGENCIES = ["สูง", "กลาง"];

const urgencyTone = (u: string | undefined): Tone => {
  if (!u) return "neutral";
  if (u.includes("สูง") || u.toLowerCase() === "high") return "error";
  if (u.includes("กลาง") || u.toLowerCase() === "medium") return "warning";
  return "neutral";
};

const Chip: React.FC<{ active: boolean; onClick: () => void; children: React.ReactNode; testId?: string }> = ({ active, onClick, children, testId }) => (
  <button
    type="button"
    data-testid={testId}
    onClick={onClick}
    className={cx("f-pill cursor-pointer", active ? "border-[#0F6CBD] bg-[#0F6CBD] text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50")}
  >
    {children}
  </button>
);

export const OpportunitiesPanel: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const { openLineage, openOwner, dataVersion } = useStudio();
  const [opps, setOpps] = useState<EnrichedOpportunity[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [type, setType] = useState("");
  const [urgency, setUrgency] = useState("");
  const [lane, setLane] = useState("");
  const [query, setQuery] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [base, fusion] = await Promise.all([
        apiFetch<{ items: EnrichedOpportunity[] }>("/v1/opportunities", actor),
        fetchFusion(actor, { limit: 80 }).catch(() => null),
      ]);
      const enriched = new Map((fusion?.opportunities ?? []).map((o) => [o.opportunity_id, o]));
      const normOpp = (o: EnrichedOpportunity): EnrichedOpportunity => {
        const rec = o as Record<string, unknown>;
        const ownerId = typeof rec.owner_id === "string" ? rec.owner_id : "";
        const ownerName = typeof rec.owner_name === "string" ? rec.owner_name : "";
        return {
          ...o,
          source_title: o.source_title ?? (rec.raw_title as string | null | undefined) ?? null,
          owner: o.owner ?? (ownerId ? { owner_id: ownerId, name: ownerName || ownerId } : null),
          partners: o.partners ?? [],
          evidence_ids: o.evidence_ids ?? [],
        };
      };
      const merged: EnrichedOpportunity[] = (base.items ?? []).map((o) => normOpp({ ...o, ...(enriched.get(o.opportunity_id) ?? {}) }));
      // opportunities only present in the fused view
      for (const o of fusion?.opportunities ?? []) {
        if (!merged.some((m) => m.opportunity_id === o.opportunity_id)) merged.push(normOpp(o));
      }
      setOpps(merged);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดโอกาสไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  }, [actor]);

  useEffect(() => {
    void load();
  }, [load, dataVersion]);

  const lanes = useMemo(() => Array.from(new Set(opps.map((o) => o.pipeline || o.lane || "").filter(Boolean))), [opps]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return opps.filter((o) => {
      if (type && !(o.opportunity_type ?? "").includes(type)) return false;
      if (urgency && !(o.urgency ?? "").includes(urgency)) return false;
      if (lane && (o.pipeline || o.lane) !== lane) return false;
      if (!q) return true;
      const hay = [o.title, o.what_changed, o.who, o.why_now, o.betimes_fit, o.source_title, o.source_url, ...(o.partners ?? []).map((p) => p.name)].join(" ").toLowerCase();
      return hay.includes(q);
    });
  }, [opps, type, urgency, lane, query]);

  const countBy = (t: string) => opps.filter((o) => (o.opportunity_type ?? "").includes(t)).length;

  return (
    <div className="space-y-4" data-testid="opportunities-panel">
      <div className="grid gap-3 sm:grid-cols-5">
        <KpiTile label="ทั้งหมด" value={opps.length} testId="opps-kpi-total" />
        {TYPES.map((t) => (
          <KpiTile key={t} label={t} value={countBy(t)} tone={t === "โครงการใหม่" ? "info" : "neutral"} />
        ))}
      </div>

      <div className="f-card-pad space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="f-section-title mr-1">ประเภท</span>
          <Chip active={type === ""} onClick={() => setType("")} testId="opp-filter-type-all">ทั้งหมด</Chip>
          {TYPES.map((t) => (
            <Chip key={t} active={type === t} onClick={() => setType(type === t ? "" : t)} testId={`opp-filter-type-${t}`}>{t}</Chip>
          ))}
          <span className="f-section-title ml-3 mr-1">ความเร่งด่วน</span>
          {URGENCIES.map((u) => (
            <Chip key={u} active={urgency === u} onClick={() => setUrgency(urgency === u ? "" : u)} testId={`opp-filter-urgency-${u}`}>{u}</Chip>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select className="f-select" value={lane} onChange={(e) => setLane(e.target.value)} data-testid="opp-filter-lane" aria-label="Lane">
            <option value="">ทุก Lane</option>
            {lanes.map((l) => <option key={l} value={l}>{l}</option>)}
          </select>
          <div className="relative min-w-[240px] flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
            <input className="f-input pl-8" placeholder="ค้นหาโอกาส พาร์ทเนอร์ แหล่งข่าว…" value={query} onChange={(e) => setQuery(e.target.value)} data-testid="opp-filter-search" />
          </div>
          <button type="button" className="f-btn" onClick={() => void load()}>
            <RefreshCw className={cx("h-3.5 w-3.5", loading && "animate-spin")} /> รีเฟรช
          </button>
        </div>
      </div>

      {error && <Notice tone="error">{error}</Notice>}
      {loading && opps.length === 0 && <div className="flex items-center gap-2 py-6 text-[13px] text-slate-500"><Loader2 className="h-4 w-4 animate-spin" /> กำลังโหลด…</div>}

      <div className="space-y-3" data-testid="opportunity-list">
        {!loading && filtered.length === 0 && <EmptyState>ไม่พบโอกาสตามตัวกรอง</EmptyState>}
        {filtered.map((o) => (
          <article key={o.opportunity_id} data-testid={`opportunity-${o.opportunity_id}`} className="f-card-pad">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-[16px] font-semibold text-slate-900">{o.title}</h3>
              {o.urgency && <StatusPill tone={urgencyTone(o.urgency)}>{o.urgency}</StatusPill>}
              {o.opportunity_type && <span className="f-pill border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]">{o.opportunity_type}</span>}
              {o.pipeline && <span className="f-pill border-slate-200 bg-[#F0F2F5] text-slate-600">{o.pipeline}</span>}
            </div>

            <div className="mt-2">
              <InputSourceStrip
                actor={actor}
                testId={`opp-input-${o.opportunity_id}`}
                label={o.source_url_kind === "reference" ? "แหล่งอ้างอิงทางการ (Input Source)" : "ที่มาของข้อมูลดิบ (Input Source)"}
                title={o.source_title || o.source_name || undefined}
                preview={o.input_preview}
                url={o.source_url}
                urlKind={o.source_url_kind}
                kind={o.raw_id ? "online" : null}
                id={o.raw_id ?? null}
                origin={o.data_origin}
                ownerName={o.owner?.name ?? null}
              />
            </div>
            {(o.channel || o.owner) && (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                {o.channel && <span className="f-pill border-slate-200 bg-[#F0F2F5] text-slate-600">{o.channel}</span>}
                {o.owner && <OwnerBadge owner={o.owner} onOpen={openOwner} canEdit={false} />}
              </div>
            )}

            <dl className="mt-3 grid gap-x-6 gap-y-1 text-[13px] text-slate-700 md:grid-cols-2">
              <div><span className="font-medium">อะไรเปลี่ยน: </span>{o.what_changed}</div>
              <div><span className="font-medium">ใคร: </span>{o.who}</div>
              <div><span className="font-medium">ทำไมตอนนี้: </span>{o.why_now}</div>
              <div><span className="font-medium">เราช่วยได้อย่างไร: </span>{o.betimes_fit}</div>
              <div><span className="font-medium">ข้ออนุมาน: </span>{o.inference}</div>
              <div><span className="font-medium">คำถามที่ยังเปิด: </span>{o.open_question}</div>
            </dl>

            <div className="mt-3 text-[13px]">
              <div className="font-medium">พาร์ทเนอร์ที่เข้าได้</div>
              <ul className="mt-1 list-disc pl-5 text-slate-700">
                {(o.partners ?? []).map((p) => (
                  <li key={p.name}>{p.name} — {p.why}</li>
                ))}
              </ul>
            </div>

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2.5">
              <div className="flex flex-wrap items-center gap-1">
                <span className="text-[11px] text-slate-500">หลักฐานอ้างอิง:</span>
                {(o.evidence_ids ?? []).length === 0 && <span className="text-[11px] text-slate-400">—</span>}
                {(o.evidence_ids ?? []).slice(0, 6).map((id) => (
                  <span key={id} className="rounded bg-[#F0F2F5] px-1.5 py-0.5 font-mono text-[10px] text-slate-600">{id}</span>
                ))}
              </div>
              <button
                type="button"
                className="f-btn f-btn-sm"
                disabled={!o.raw_id}
                data-testid={`opp-lineage-${o.opportunity_id}`}
                onClick={() => openLineage("online", o.raw_id as string)}
              >
                <GitMerge className="h-3 w-3" /> ดูข้อมูลดิบและที่มา
              </button>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
};
