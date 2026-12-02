import React, { useEffect, useState } from "react";
import { ArrowDown, RefreshCw, Rocket } from "lucide-react";
import { AuthUser, apiFetch } from "../api";
import type { NavKey } from "../components/Shell";
import { StoresPanel } from "../components/StoresPanel";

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
  { key: "upload", letter: "A", label: "อัปโหลดไฟล์", hint: "คนในทีมส่งผ่านหน้าเว็บ", countKeys: ["upload"] },
  { key: "collector", letter: "B", label: "ตัวดึงอัตโนมัติ", hint: "RSS / เว็บหน่วยงาน / ค้นคำสำคัญ", countKeys: ["collector"] },
  { key: "agent", letter: "C", label: "AI agent (REST/MCP)", hint: "agent ส่งเข้าหรือสั่งเครื่องมือ", countKeys: ["agent"] },
  { key: "webhook", letter: "D", label: "TinyFish / โอเพนซอร์ส", hint: "webhook และ SearXNG / Crawl4AI", countKeys: ["webhook", "search"] },
];

const STEPS: Array<{ n: number; label: string; hint: string }> = [
  { n: 1, label: "รับเข้า", hint: "Gateway กันซ้ำ" },
  { n: 2, label: "อ่านต้นฉบับ", hint: "แยกข้อความ เก็บไฟล์" },
  { n: 3, label: "กำกับคำ", hint: "คำสำคัญ + กรอง" },
  { n: 4, label: "กราฟ + โน้ต", hint: "Neo4j / Obsidian" },
  { n: 5, label: "เทียบกฎหมาย", hint: "สิ่งที่เปลี่ยน" },
  { n: 6, label: "สัญญาณ", hint: "ค้นหาประเด็น" },
  { n: 7, label: "นำเข้า Ontology", hint: "ผลวิเคราะห์ + หลักฐาน" },
];

export const DashboardPage: React.FC<{ actor: AuthUser; onNav?: (key: NavKey) => void }> = ({ actor, onNav }) => {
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
  const [storesTick, setStoresTick] = useState(0);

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

  const channelCount = (keys: string[]) => keys.reduce((n, k) => n + (channels[k] ?? 0), 0);
  const providerText = Object.entries(providers)
    .filter(([name]) => name !== "unknown")
    .map(([name, n]) => `${name} ${n}`)
    .join(" · ");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">หน้าหลัก</h2>
          <p className="text-sm text-slate-500">ภาพรวมทั้งวงจร: ช่องทางนำเข้า A–D → Gateway → Step 1–7 → ปลายทาง 4 ฐาน</p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} /> รีเฟรช
          </button>
          <button
            type="button"
            data-testid="seed-fixtures-btn"
            disabled={seeding || actor.role === "viewer"}
            onClick={() => void handleSample()}
            className="rounded-lg border border-blue-300 bg-blue-50 px-4 py-2 text-sm font-medium text-blue-800 disabled:opacity-50"
          >
            {seeding ? "กำลังใส่ตัวอย่าง..." : "ใส่ตัวอย่างข่าว"}
          </button>
          {onNav && (
            <button
              type="button"
              data-testid="home-open-guide"
              onClick={() => onNav("guide")}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white"
            >
              <Rocket className="h-4 w-4" /> เริ่มต้นเชื่อมข้อมูล
            </button>
          )}
        </div>
      </div>

      {message && <div className="rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{message}</div>}
      {error && <div className="rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}
      {payloads === 0 && (
        <div className="rounded-xl border border-dashed border-blue-300 bg-blue-50 px-4 py-3 text-sm text-blue-900" data-testid="empty-hint">
          ยังไม่มีข้อมูลเข้าระบบ เริ่มจากกด <b>เริ่มต้นเชื่อมข้อมูล</b> เลือกช่องทาง A–D แล้วกดลองส่ง หรือกด <b>ใส่ตัวอย่างข่าว</b> เพื่อดูภาพรวมทันที
        </div>
      )}

      <div className="rounded-xl border border-slate-200 bg-white p-4" data-testid="dataflow-strip">
        <div className="mb-3 text-sm font-semibold text-slate-800">ทางเดินของข้อมูล (นับจากข้อมูลจริงในระบบ)</div>

        <div className="mb-1 text-xs font-medium text-slate-500">ช่องทางนำเข้า</div>
        <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-4" data-testid="channel-cards">
          {CHANNELS.map((c) => (
            <button
              key={c.key}
              type="button"
              data-testid={`home-channel-${c.letter}`}
              onClick={() => onNav?.("guide")}
              className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-3 text-left hover:border-blue-300 hover:bg-blue-50"
            >
              <div className="flex items-center gap-2">
                <span className="flex h-6 w-6 items-center justify-center rounded-md bg-slate-900 text-xs font-bold text-white">{c.letter}</span>
                <span className="text-sm font-semibold text-slate-900">{c.label}</span>
              </div>
              <div className="mt-1 text-[11px] text-slate-500">{c.hint}</div>
              <div className="mt-1 text-lg font-bold text-slate-900">{channelCount(c.countKeys).toLocaleString("th-TH")}</div>
            </button>
          ))}
        </div>

        <div className="my-2 flex items-center justify-center gap-2 text-xs text-slate-500">
          <ArrowDown className="h-4 w-4" /> Gateway: ตรวจสิทธิ์ · กันซ้ำด้วย hash · บันทึกที่มา (provenance)
        </div>

        <div className="grid gap-2 md:grid-cols-4 xl:grid-cols-7" data-testid="step-cards">
          {STEPS.map((s) => (
            <div key={s.n} className="rounded-lg bg-slate-50 px-3 py-3 text-sm" data-testid={`step-card-${s.n}`}>
              <div className="text-xs text-slate-500">Step {s.n}</div>
              <div className="font-semibold text-slate-900">{s.label}</div>
              <div className="text-[11px] text-slate-500">{s.hint}</div>
              <div className="mt-1 font-mono text-sm font-bold text-slate-800" data-testid={`step-count-${s.n}`}>{steps[String(s.n)] ?? 0}</div>
            </div>
          ))}
        </div>

        <div className="mt-3 text-xs text-slate-500" data-testid="channel-counts">
          upload {channels.upload || 0} · collector {channels.collector || 0} · agent {channels.agent || 0} · webhook {channels.webhook || 0} · demo{" "}
          {channels.demo || 0}
          {providerText && <span data-testid="provider-counts"> · ผู้ให้บริการ: {providerText}</span>}
        </div>
        <div className="mt-3 text-sm" data-testid="system-ready">
          {ready ? "ระบบพร้อมใช้งาน" : "กำลังตรวจสอบระบบ"}
        </div>
      </div>

      <StoresPanel actor={actor} refreshKey={storesTick} />

      <div className="space-y-2">
        <h3 className="text-lg font-semibold text-slate-900">กลุ่มแหล่งข้อมูลที่เฝ้าอยู่</h3>
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          {pipes.map((p) => (
            <div key={p.id} data-testid={`pipeline-${p.id}`} className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="text-xs text-slate-500">{p.hub_name}</div>
              <div className="text-lg font-semibold">{p.label}</div>
              <p className="mt-1 text-sm text-slate-600">{p.summary}</p>
              <div className="mt-2 text-sm font-medium text-slate-800">เปิดติดตาม {p.active.length} เว็บ</div>
            </div>
          ))}
        </div>
      </div>

      <details className="rounded-xl border border-slate-200 bg-white p-4" data-testid="today-opportunities">
        <summary className="cursor-pointer text-sm font-semibold text-slate-800">
          ส่วนที่ 3 (ต่อยอดนอกขอบเขตรับรอง PoC): โอกาสที่ควรดู {opps.length} รายการ
        </summary>
        <p className="mt-2 text-xs text-slate-500">
          เป็นตัวอย่างการต่อยอดจากฐานความรู้ในส่วนที่ 2 (ก่อนขาย/หลังขาย) ไม่ใช่เกณฑ์ตรวจรับของ Step 1–7
        </p>
        <div className="mt-3 space-y-3">
          {opps.map((o) => (
            <article key={o.opportunity_id} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="flex flex-wrap items-center gap-2">
                <h4 className="text-base font-semibold">{o.title}</h4>
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-900">{o.urgency}</span>
                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs">{o.opportunity_type}</span>
              </div>
              <p className="mt-2 text-sm text-slate-700">{o.what_changed}</p>
              <p className="mt-1 text-sm text-slate-600">พาร์ทเนอร์ที่เข้าได้: {o.partners.map((p) => p.name).join(", ")}</p>
            </article>
          ))}
        </div>
      </details>
    </div>
  );
};
