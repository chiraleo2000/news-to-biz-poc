import React, { useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowRight,
  CornerDownLeft,
  Database,
  FileSearch,
  GitMerge,
  KeyRound,
  Cable,
  LayoutDashboard,
  Presentation,
  RefreshCw,
  Rocket,
  Sparkles,
  TrendingUp,
  UserCog,
} from "lucide-react";
import {
  AuthUser,
  DataAssetRow,
  DataAssetsSummary,
  DataOwnerSummary,
  apiFetch,
  fetchDataAssets,
  fetchDataOwners,
  hostnameOf,
  seedShowcase,
  shortTime,
} from "../api";
import type { NavKey } from "../components/StudioContext";
import { StoresPanel } from "../components/StoresPanel";
import { AutoPill, InputPreview, KpiTile, Notice, OriginBadge, PageHeader, SourceLinkPill, StatusPill, cx, sourceKindLabel } from "../components/FoundryUI";
import { useStudio } from "../components/StudioContext";

interface Opportunity {
  opportunity_id: string;
  title: string;
  pipeline: string;
  what_changed: string;
  who: string;
  why_now: string;
  betimes_fit: string;
  opportunity_type: string;
  inference: string;
  open_question: string;
  urgency: string;
  partners: Array<{ name: string; why: string }>;
  source_url?: string | null;
  data_origin?: string | null;
}

interface Pipeline {
  id: string;
  label: string;
  summary: string;
  hub_name: string;
  active: unknown[];
}

interface SummaryData {
  services: Record<string, boolean>;
  totals: { payloads?: number; active_sources: number; pending_proposals: number };
  channel_counts?: Record<string, number>;
  provider_counts?: Record<string, number>;
  steps?: Record<string, number>;
}

const CHANNELS: Array<{ key: string; letter: string; label: string; hint: string; countKeys: string[] }> = [
  { key: "upload", letter: "A", label: "ไฟล์ที่ทีมอัปโหลด", hint: "ส่งผ่านหน้าเว็บ", countKeys: ["upload"] },
  { key: "collector", letter: "B", label: "ตัวดึงข่าวอัตโนมัติ", hint: "RSS / เว็บหน่วยงาน", countKeys: ["collector"] },
  { key: "agent", letter: "C", label: "AI Agent ส่งเข้า", hint: "ผ่าน REST / MCP", countKeys: ["agent"] },
  { key: "webhook", letter: "D", label: "เฝ้าเว็บและค้นหา", hint: "TinyFish / SearXNG / Crawl4AI", countKeys: ["webhook", "search"] },
];

const STEPS: Array<{ n: number; label: string; hint: string }> = [
  { n: 1, label: "รับเข้า", hint: "กันข้อมูลซ้ำ" },
  { n: 2, label: "อ่านต้นฉบับ", hint: "แยกข้อความ เก็บไฟล์" },
  { n: 3, label: "คัดกรองคำสำคัญ", hint: "เลือกเฉพาะที่เกี่ยวข้อง" },
  { n: 4, label: "เชื่อมความสัมพันธ์", hint: "กราฟความรู้" },
  { n: 5, label: "เทียบกฎหมาย", hint: "สิ่งที่เปลี่ยน" },
  { n: 6, label: "จับสัญญาณ", hint: "ประเด็นที่น่าสนใจ" },
  { n: 7, label: "สร้างโอกาส (นำเข้า Ontology)", hint: "ผลวิเคราะห์ + หลักฐาน" },
];

const ROLES: Array<{ id: string; n: number; title: string; tag: string; desc: string; icon: React.ReactNode; testId?: string }> = [
  { id: "admin", n: 1, title: "นำข้อมูลเข้า", tag: "Data Admin", desc: "เชื่อมแหล่งข่าวและไฟล์ ระบบดึงให้เอง", icon: <Cable className="h-4 w-4" /> },
  { id: "steward", n: 2, title: "ดูแลคุณภาพ", tag: "Data Steward", desc: "มีเจ้าของ ตรวจที่มา คัดข้อมูลไม่ดี", icon: <UserCog className="h-4 w-4" />, testId: "home-open-owners" },
  { id: "analyst", n: 3, title: "ค้นหาและตรวจสอบ", tag: "Data Analyst", desc: "ค้นข้อมูลและย้อนดูต้นฉบับ", icon: <Database className="h-4 w-4" />, testId: "home-open-assets" },
  { id: "scientist", n: 4, title: "หาแนวโน้ม", tag: "Data Scientist", desc: "คำมาแรง ความเชื่อมโยง สัญญาณ", icon: <TrendingUp className="h-4 w-4" />, testId: "home-open-trends" },
  { id: "visualize", n: 5, title: "นำเสนอผล", tag: "Data Visualize", desc: "โอกาสทางธุรกิจพร้อมหลักฐาน", icon: <Presentation className="h-4 w-4" />, testId: "home-open-signals" },
];

export const DashboardPage: React.FC<{ actor: AuthUser; onNav?: (key: NavKey) => void }> = ({ actor, onNav }) => {
  const { openExplore, openOwner, openLineage, navigate } = useStudio();
  const [opps, setOpps] = useState<Opportunity[]>([]);
  const [pipes, setPipes] = useState<Pipeline[]>([]);
  const [ready, setReady] = useState(false);
  const [steps, setSteps] = useState<Record<string, number>>({});
  const [channels, setChannels] = useState<Record<string, number>>({});
  const [providers, setProviders] = useState<Record<string, number>>({});
  const [payloads, setPayloads] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [seeding, setSeeding] = useState(false);
  const [seedingShowcase, setSeedingShowcase] = useState(false);
  const [storesTick, setStoresTick] = useState(0);
  const [assetSummary, setAssetSummary] = useState<DataAssetsSummary | null>(null);
  const [ownerSummary, setOwnerSummary] = useState<DataOwnerSummary | null>(null);
  const [latest, setLatest] = useState<DataAssetRow[]>([]);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const [opp, catalog, summary] = await Promise.all([
        apiFetch<{ items: Opportunity[] }>("/v1/opportunities", actor),
        apiFetch<{ pipelines: Pipeline[] }>("/v1/source-catalog", actor),
        apiFetch<SummaryData>("/v1/dashboard/summary", actor),
      ]);
      setOpps(opp.items);
      setPipes(catalog.pipelines);
      const services = summary.services || {};
      setReady(Boolean(services.postgres && services.redis && services.minio && services.neo4j));
      setSteps(summary.steps || {});
      setChannels(summary.channel_counts || {});
      setProviders(summary.provider_counts || {});
      setPayloads(summary.totals?.payloads ?? null);
      setStoresTick((n) => n + 1);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดข้อมูลไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
    // governance + asset KPIs + the latest real inputs are optional: never block the overview on them
    void Promise.all([
      fetchDataAssets(actor, { limit: 1 }),
      fetchDataAssets(actor, { origin: "online", limit: 8 }),
      fetchDataAssets(actor, { origin: "on_prem", limit: 3 }),
    ])
      .then(([all, on, off]) => {
        setAssetSummary(all.summary);
        const online = on.items.filter((a) => a.input_preview || a.source_url).slice(0, 4);
        setLatest([...online, ...off.items.filter((a) => a.input_preview).slice(0, 2)]);
      })
      .catch(() => {
        setAssetSummary(null);
        setLatest([]);
      });
    void fetchDataOwners(actor).then((r) => setOwnerSummary(r.summary)).catch(() => setOwnerSummary(null));
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSample = async () => {
    setSeeding(true);
    setMessage(null);
    try {
      await apiFetch("/v1/demo/seed-fixtures", actor, { method: "POST" });
      setMessage("ใส่ตัวอย่างข่าวและกฎหมายแล้ว ระบบจะอ่านและจัดเข้าสัญญาณให้");
      setTimeout(() => void load(), 1800);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "ใส่ตัวอย่างไม่สำเร็จ");
    } finally {
      setSeeding(false);
    }
  };

  const handleShowcase = async () => {
    setSeedingShowcase(true);
    setMessage(null);
    try {
      await seedShowcase(actor);
      setMessage("ใส่ตัวอย่างข่าวหลายช่องทาง (ลิงก์ข่าวจริง) แล้ว — ดูได้ที่ ค้นหาข้อมูลและที่มา");
      setTimeout(() => void load(), 1800);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "ใส่ตัวอย่างหลายช่องทางไม่สำเร็จ");
    } finally {
      setSeedingShowcase(false);
    }
  };

  const channelCount = (keys: string[]) => keys.reduce((n, k) => n + (channels[k] ?? 0), 0);
  const providerText = Object.entries(providers)
    .filter(([name]) => name !== "unknown")
    .map(([name, n]) => `${name} ${n}`)
    .join(" · ");
  const canWrite = actor.role !== "viewer";

  const roleMetric: Record<string, { text: string; tone: "healthy" | "warning" | "info" | "neutral"; go: () => void }> = {
    admin: { text: payloads === null ? "—" : `รับเข้าแล้ว ${payloads.toLocaleString("th-TH")} รายการ`, tone: "info", go: () => navigate("connectors") },
    steward: {
      text: ownerSummary ? (ownerSummary.unassigned_sources > 0 ? `ยังไม่มีเจ้าของ ${ownerSummary.unassigned_sources} แหล่ง` : "ทุกแหล่งมีเจ้าของแล้ว") : "—",
      tone: ownerSummary && ownerSummary.unassigned_sources > 0 ? "warning" : "healthy",
      go: () => openOwner(),
    },
    analyst: { text: assetSummary ? `ตรวจต้นฉบับได้ ${(assetSummary.online_assets + assetSummary.on_prem_assets).toLocaleString("th-TH")} รายการ` : "—", tone: "info", go: () => openExplore("assets") },
    scientist: { text: assetSummary ? `เชื่อมกราฟแล้ว ${assetSummary.fused_to_graph.toLocaleString("th-TH")} รายการ` : "—", tone: "info", go: () => openExplore("trends") },
    visualize: { text: `ได้โอกาสแล้ว ${(steps["7"] ?? 0).toLocaleString("th-TH")} รายการ`, tone: "healthy", go: () => openExplore("signals") },
  };

  return (
    <div className="space-y-4">
      <PageHeader
        icon={<LayoutDashboard className="h-5 w-5" />}
        title="ภาพรวมวงจรข้อมูล"
        subtitle="ข้อมูลไหลเข้า → ระบบประมวลผลเองอัตโนมัติ → ได้ผลลัพธ์ · กดดูต้นฉบับย้อนกลับได้ทุกจุด"
        actions={
          <>
            <button type="button" onClick={() => void load()} className="f-btn" aria-label="รีเฟรช">
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> รีเฟรช
            </button>
            {onNav && (
              <button type="button" data-testid="home-open-guide" onClick={() => onNav("guide")} className="f-btn">
                <Rocket className="h-3.5 w-3.5" /> เริ่มต้นเชื่อมข้อมูล
              </button>
            )}
            <button type="button" className="f-btn-primary" onClick={() => openExplore("assets")} data-testid="home-open-raw">
              <FileSearch className="h-3.5 w-3.5" /> ดูข้อมูลดิบทั้งหมด
            </button>
          </>
        }
      />

      {message && <Notice tone="success">{message}</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      {payloads === 0 && (
        <div className="rounded-md border border-dashed border-[#B4D6FA] bg-[#EBF3FC] px-4 py-3 text-[13px] text-[#0C3B66]" data-testid="empty-hint">
          ยังไม่มีข้อมูลเข้าระบบ เริ่มจากกด <b>เริ่มต้นเชื่อมข้อมูล</b> เลือกช่องทาง A–D แล้วกดลองส่ง หรือเปิด <b>เครื่องมือสำหรับผู้ดูแลระบบ</b> ด้านล่างเพื่อใส่ตัวอย่างข่าว
        </div>
      )}

      {/* Closed loop of the five data-management roles ------------------------------------------------ */}
      <section className="f-card overflow-hidden" data-testid="role-loop">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-[#FAFBFD] px-4 py-2.5">
          <div className="text-[13px] font-semibold text-slate-800">วงจรจัดการข้อมูลครบทั้ง 5 บทบาท</div>
          <AutoPill>ระบบทำงานต่อเนื่อง ไม่ต้องกดสั่ง</AutoPill>
        </div>
        <div className="grid divide-y divide-line md:grid-cols-5 md:divide-x md:divide-y-0">
          {ROLES.map((r, i) => {
            const m = roleMetric[r.id];
            return (
              <button
                key={r.id}
                type="button"
                data-testid={r.testId ?? `home-role-${r.id}`}
                onClick={m.go}
                className="group relative px-4 py-3 text-left hover:bg-[#EBF3FC]"
              >
                <div className="flex items-center gap-2">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-[#0F6CBD] text-[12px] font-bold text-white">{r.n}</span>
                  <span className="text-[#0F6CBD]">{r.icon}</span>
                  <span className="text-[14px] font-semibold text-slate-900">{r.title}</span>
                </div>
                <div className="mt-0.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">{r.tag}</div>
                <div className="mt-1 text-[12px] leading-snug text-slate-600">{r.desc}</div>
                <div className={cx("mt-2 text-[12px] font-semibold", m.tone === "warning" ? "text-[#8A5100]" : m.tone === "healthy" ? "text-[#107C41]" : "text-[#0F6CBD]")}>{m.text}</div>
                {i < ROLES.length - 1 && <ArrowRight className="absolute right-[-9px] top-1/2 z-10 hidden h-4 w-4 -translate-y-1/2 rounded-full bg-white text-slate-400 md:block" />}
              </button>
            );
          })}
        </div>
        <div className="flex items-center gap-2 border-t border-line bg-[#F4F9FE] px-4 py-2 text-[12px] text-slate-600">
          <CornerDownLeft className="h-3.5 w-3.5 text-[#0F6CBD]" />
          ผลลัพธ์ย้อนกลับมาปรับคำสำคัญ แหล่งข่าว และเจ้าของข้อมูล — วนครบเป็นวงจร
          <button type="button" className="ml-auto inline-flex items-center gap-1 text-[#0F6CBD] hover:underline" onClick={() => navigate("keywords")}>
            <KeyRound className="h-3 w-3" /> ปรับคำสำคัญ
          </button>
        </div>
      </section>

      {/* Input -> Auto pipeline -> Output ---------------------------------------------------------------- */}
      <div className="f-card-pad" data-testid="dataflow-strip">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="text-[14px] font-semibold text-slate-800">ทางเดินของข้อมูล: Input → ระบบประมวลผลเอง → Output</div>
          <div className="inline-flex items-center gap-2 text-[13px]" data-testid="system-ready">
            <span className={`h-2 w-2 rounded-full ${ready ? "bg-[#107C41]" : "bg-slate-300"}`} />
            {ready ? "ระบบพร้อมใช้งาน" : "กำลังตรวจสอบระบบ"}
          </div>
        </div>

        <div className="f-section-title mb-1">① Input — ข้อมูลเข้ามาจากไหน (นับจากข้อมูลจริง)</div>
        <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-4" data-testid="channel-cards">
          {CHANNELS.map((c) => (
            <button
              key={c.key}
              type="button"
              data-testid={`home-channel-${c.letter}`}
              onClick={() => openExplore("assets")}
              className="rounded-md border border-line bg-[#FAFBFD] px-3 py-3 text-left hover:border-[#0F6CBD] hover:bg-[#EBF3FC]"
              title="ดูรายการข้อมูลดิบและที่มา"
            >
              <div className="flex items-center gap-2">
                <span className="flex h-6 w-6 items-center justify-center rounded-md bg-[#0F6CBD] text-xs font-bold text-white">{c.letter}</span>
                <span className="text-[13px] font-semibold text-slate-900">{c.label}</span>
              </div>
              <div className="mt-1 text-[11px] text-slate-500">{c.hint}</div>
              <div className="mt-1 text-[20px] font-semibold tabular-nums text-slate-900">{channelCount(c.countKeys).toLocaleString("th-TH")}</div>
            </button>
          ))}
        </div>

        <div className="my-2 flex items-center justify-center gap-2 text-xs text-slate-500">
          <ArrowDown className="h-4 w-4" /> ② ระบบทำให้อัตโนมัติ 7 ขั้น (ตรวจสิทธิ์ กันซ้ำ และบันทึกที่มาให้ทุกรายการ)
        </div>

        <div className="grid gap-2 md:grid-cols-4 xl:grid-cols-7" data-testid="step-cards">
          {STEPS.map((s) => (
            <div key={s.n} className="rounded-md border border-line bg-[#FAFBFD] px-3 py-2.5 text-sm" data-testid={`step-card-${s.n}`}>
              <div className="text-[10px] font-semibold text-[#0F6CBD]">ขั้น {s.n}</div>
              <div className="text-[13px] font-semibold leading-tight text-slate-900">{s.label}</div>
              <div className="text-[11px] text-slate-500">{s.hint}</div>
              <div className="mt-1 text-[15px] font-semibold tabular-nums text-slate-800" data-testid={`step-count-${s.n}`}>{steps[String(s.n)] ?? 0}</div>
            </div>
          ))}
        </div>

        <div className="my-2 flex items-center justify-center gap-2 text-xs text-slate-500">
          <ArrowDown className="h-4 w-4" /> ③ Output — ผลลัพธ์ที่ใช้งานได้ และย้อนกลับไปดู Input ได้
        </div>
        <div className="grid gap-2 md:grid-cols-3" data-testid="output-cards">
          <button type="button" className="rounded-md border border-[#A7D7B9] bg-[#E6F4EA]/60 px-3 py-2.5 text-left hover:bg-[#E6F4EA]" onClick={() => openExplore("signals")}>
            <div className="text-[11px] font-semibold text-[#107C41]">โอกาสทางธุรกิจ</div>
            <div className="text-[20px] font-semibold tabular-nums text-slate-900">{(steps["7"] ?? 0).toLocaleString("th-TH")}</div>
          </button>
          <button type="button" className="rounded-md border border-[#DDD6FE] bg-[#F3EFFE]/70 px-3 py-2.5 text-left hover:bg-[#F3EFFE]" onClick={() => openExplore("graph")}>
            <div className="text-[11px] font-semibold text-[#6B21A8]">เชื่อมเข้ากราฟความรู้</div>
            <div className="text-[20px] font-semibold tabular-nums text-slate-900">{(assetSummary?.fused_to_graph ?? steps["4"] ?? 0).toLocaleString("th-TH")}</div>
          </button>
          <button type="button" className="rounded-md border border-[#B4D6FA] bg-[#EBF3FC]/70 px-3 py-2.5 text-left hover:bg-[#EBF3FC]" onClick={() => openExplore("trends")}>
            <div className="text-[11px] font-semibold text-[#0F6CBD]">สัญญาณและคำมาแรง</div>
            <div className="text-[20px] font-semibold tabular-nums text-slate-900">{(steps["6"] ?? 0).toLocaleString("th-TH")}</div>
          </button>
        </div>

        <div className="mt-3 text-[11px] text-slate-400" data-testid="channel-counts">
          ตัวเลขตามช่องทาง: upload {channels.upload || 0} · collector {channels.collector || 0} · agent {channels.agent || 0} · webhook {channels.webhook || 0} · demo {channels.demo || 0}
          {providerText && <span data-testid="provider-counts"> · ผู้ให้บริการ: {providerText}</span>}
        </div>
      </div>

      {/* The real inputs, clickable back to the raw source --------------------------------------------- */}
      <section className="f-card-pad" data-testid="latest-inputs">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-[14px] font-semibold text-slate-900">ตัวอย่างข้อมูลขาเข้าล่าสุด (คลิกดูต้นฉบับ)</h3>
          <button type="button" className="text-[12px] text-[#0F6CBD] hover:underline" onClick={() => openExplore("assets")}>
            ดูทั้งหมด →
          </button>
        </div>
        {latest.length === 0 ? (
          <div className="rounded-md border border-dashed border-slate-300 bg-[#FAFBFD] px-4 py-5 text-center text-[13px] text-slate-500">
            {loading || assetSummary === null ? "กำลังโหลดตัวอย่างข้อมูลขาเข้า…" : "ยังไม่มีข้อมูลขาเข้า"}
          </div>
        ) : (
          <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {latest.map((a) => (
              <div
                key={`${a.asset_kind}-${a.asset_id}`}
                data-testid={`latest-input-${a.asset_id}`}
                role="button"
                tabIndex={0}
                onClick={() => openLineage(a.asset_kind, a.asset_id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") openLineage(a.asset_kind, a.asset_id);
                }}
                className="cursor-pointer rounded-md border border-[#B4D6FA] bg-[#F4F9FE] p-3 hover:border-[#0F6CBD] hover:bg-[#EBF3FC]"
              >
                <div className="flex items-center gap-2">
                  <OriginBadge origin={a.data_origin} compact />
                  <span className="truncate text-[11px] text-slate-500">{sourceKindLabel(a)}</span>
                  <span className="ml-auto shrink-0 text-[10px] text-slate-400">{shortTime(a.observed_at)}</span>
                </div>
                <div className="mt-1 line-clamp-1 text-[13px] font-semibold text-slate-900">{a.title}</div>
                <InputPreview text={a.input_preview} lines={3} className="mt-0.5" />
                <div className="mt-2 flex items-center justify-between gap-2">
                  {a.source_url ? <SourceLinkPill url={a.source_url} /> : <SourceLinkPill fileName={a.filename} />}
                  <span className="inline-flex shrink-0 items-center gap-1 text-[11px] font-semibold text-[#0F6CBD]">
                    <FileSearch className="h-3 w-3" /> ดูต้นฉบับ
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Quality + governance (calm KPIs, informational only) -------------------------------------------- */}
      {ownerSummary && (
        <div className="space-y-2">
          <h3 className="text-[14px] font-semibold text-slate-900">คุณภาพและการกำกับดูแลข้อมูล</h3>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5" data-testid="governance-kpis">
            <KpiTile label="เจ้าของข้อมูล" value={ownerSummary.total_owners} hint={`ใช้งานอยู่ ${ownerSummary.active_owners}`} />
            <KpiTile label="แหล่งที่ยังไม่มีเจ้าของ" value={ownerSummary.unassigned_sources} tone={ownerSummary.unassigned_sources > 0 ? "warning" : "healthy"} />
            <KpiTile label="ข้อมูลที่ยังไม่มีเจ้าของ" value={ownerSummary.unassigned_assets} tone={ownerSummary.unassigned_assets > 0 ? "warning" : "healthy"} />
            <KpiTile label="ข้อมูลที่ถูกกักตรวจ" value={ownerSummary.open_quarantine} tone={ownerSummary.open_quarantine > 0 ? "error" : "healthy"} />
            <KpiTile label="คำขอรออนุมัติ" value={ownerSummary.pending_requests} tone={ownerSummary.pending_requests > 0 ? "warning" : "neutral"} />
          </div>
        </div>
      )}

      <section className="f-card overflow-hidden" data-testid="convergence-header">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <div className="flex items-center gap-2">
            <OriginBadge origin="online" />
            <span className="text-[18px] font-semibold tabular-nums text-[#0F6CBD]">{assetSummary?.online_assets ?? "—"}</span>
            <span className="text-[12px] text-slate-500">ข่าวและเว็บออนไลน์</span>
          </div>
          <div className="flex items-center gap-2">
            <OriginBadge origin="on_prem" />
            <span className="text-[18px] font-semibold tabular-nums text-[#107C41]">{assetSummary?.on_prem_assets ?? "—"}</span>
            <span className="text-[12px] text-slate-500">ไฟล์และคลังภายในองค์กร</span>
          </div>
          <div className="flex items-center gap-2 text-[12px] text-slate-600">
            <GitMerge className="h-4 w-4 text-[#6B21A8]" /> ผสานเป็นกราฟเดียว: {assetSummary?.fused_to_graph ?? 0} รายการ · เชื่อมโอกาส {assetSummary?.opportunities_linked ?? 0}
          </div>
        </div>
      </section>

      <div className="space-y-2">
        <h3 className="text-[15px] font-semibold text-slate-900">กลุ่มแหล่งข้อมูลที่ระบบเฝ้าให้อัตโนมัติ</h3>
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          {pipes.map((p) => (
            <div key={p.id} data-testid={`pipeline-${p.id}`} className="f-card-pad">
              <div className="text-[11px] text-slate-500">{p.hub_name}</div>
              <div className="text-[16px] font-semibold">{p.label}</div>
              <p className="mt-1 text-[13px] text-slate-600">{p.summary}</p>
              <div className="mt-2 flex items-center justify-between text-[13px] font-medium text-slate-800">
                <span>เฝ้าอยู่ {p.active.length} เว็บ</span>
                <AutoPill>อัตโนมัติ</AutoPill>
              </div>
            </div>
          ))}
        </div>
      </div>

      <details className="f-card-pad" data-testid="today-opportunities">
        <summary className="cursor-pointer text-[13px] font-semibold text-slate-800">
          โอกาสตัวอย่างจากฐานความรู้ภายใน {opps.length} รายการ (ต่อยอดนอกขอบเขตรับรอง PoC)
        </summary>
        <p className="mt-2 text-xs text-slate-500">
          เป็นตัวอย่างการต่อยอดจากฐานความรู้ภายใน (ก่อนขาย/หลังขาย) ไม่ใช่เกณฑ์ตรวจรับของ 7 ขั้นตอนอัตโนมัติ
        </p>
        <div className="mt-3 space-y-3">
          {opps.map((o) => (
            <article key={o.opportunity_id} className="rounded-md border border-line bg-[#FAFBFD] p-4">
              <div className="flex flex-wrap items-center gap-2">
                <h4 className="text-[14px] font-semibold">{o.title}</h4>
                <StatusPill tone="warning">{o.urgency}</StatusPill>
                <span className="f-pill border-slate-200 bg-[#F0F2F5] text-slate-600">{o.opportunity_type}</span>
                {o.data_origin && <OriginBadge origin={o.data_origin} compact />}
                <SourceLinkPill url={o.source_url} />
              </div>
              <p className="mt-2 text-[13px] text-slate-700">{o.what_changed}</p>
              <p className="mt-1 text-[13px] text-slate-600">พาร์ทเนอร์ที่เข้าได้: {o.partners.map((p) => p.name).join(", ")}</p>
              {o.source_url && (
                <a className="mt-1 inline-flex items-center gap-1 text-[12px] text-[#0F6CBD] hover:underline" href={o.source_url} target="_blank" rel="noopener noreferrer">
                  ที่มา: {hostnameOf(o.source_url)}
                </a>
              )}
            </article>
          ))}
        </div>
      </details>

      <StoresPanel actor={actor} refreshKey={storesTick} />

      <details className="f-card-pad" data-testid="admin-tools">
        <summary className="cursor-pointer text-[13px] font-semibold text-slate-700">เครื่องมือสำหรับผู้ดูแลระบบ (ใส่ตัวอย่างข้อมูลเพื่อสาธิต)</summary>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button type="button" data-testid="seed-fixtures-btn" disabled={seeding || !canWrite} onClick={() => void handleSample()} className="f-btn">
            {seeding ? "กำลังใส่ตัวอย่าง..." : "ใส่ตัวอย่างข่าวและกฎหมาย"}
          </button>
          <button type="button" data-testid="seed-showcase-btn" disabled={seedingShowcase || !canWrite} onClick={() => void handleShowcase()} className="f-btn">
            <Sparkles className="h-3.5 w-3.5" /> {seedingShowcase ? "กำลังใส่ตัวอย่าง..." : "ใส่ตัวอย่างข่าวหลายช่องทาง (ลิงก์จริง)"}
          </button>
          <span className="text-[11px] text-slate-500">ใช้เฉพาะตอนสาธิต — ระบบจริงรับข้อมูลเองโดยอัตโนมัติ</span>
        </div>
      </details>
    </div>
  );
};
