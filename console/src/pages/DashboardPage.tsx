import React, { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { AuthUser, apiFetch } from "../api";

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
  totals: { active_sources: number; pending_proposals: number };
  channel_counts?: Record<string, number>;
  steps?: Record<string, number>;
}

const STAGE_LABELS = ["รับเข้า", "อ่านต้นฉบับ", "กำกับคำ", "กราฟ", "เทียบกฎหมาย", "สัญญาณ", "โอกาสที่ทำได้"];

export const DashboardPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [opps, setOpps] = useState<Opportunity[]>([]);
  const [pipes, setPipes] = useState<Pipeline[]>([]);
  const [ready, setReady] = useState(false);
  const [steps, setSteps] = useState<Record<string, number>>({});
  const [channels, setChannels] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [seeding, setSeeding] = useState(false);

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
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดข้อมูลไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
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

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">หน้าหลัก</h2>
          <p className="text-sm text-slate-500">สถานะ Step 1–7 และช่องทางนำเข้า A–D</p>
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
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {seeding ? "กำลังใส่ตัวอย่าง..." : "ใส่ตัวอย่างข่าว"}
          </button>
        </div>
      </div>

      {message && <div className="rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{message}</div>}
      {error && <div className="rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}

      <div className="rounded-xl border border-slate-200 bg-white p-4" data-testid="dataflow-strip">
        <div className="mb-3 text-sm font-semibold text-slate-800">ทางเดินของข้อมูล</div>
        <div className="grid gap-2 md:grid-cols-4 xl:grid-cols-7">
          {STAGE_LABELS.map((label, idx) => (
            <div key={label} className="rounded-lg bg-slate-50 px-3 py-3 text-sm">
              <div className="text-xs text-slate-500">ขั้น {idx + 1}</div>
              <div className="font-semibold text-slate-900">{label}</div>
              <div className="text-xs text-slate-500">{steps[String(idx + 1)] ?? 0}</div>
            </div>
          ))}
        </div>
        <div className="mt-3 text-xs text-slate-500" data-testid="channel-counts">
          upload {channels.upload || 0} · collector {channels.collector || 0} · agent {channels.agent || 0} · demo {channels.demo || 0}
        </div>
        <div className="mt-3 text-sm" data-testid="system-ready">
          {ready ? "ระบบพร้อมใช้งาน" : "กำลังตรวจสอบระบบ"}
        </div>
      </div>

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

      <div data-testid="today-opportunities" className="space-y-3">
        <h3 className="text-lg font-semibold">โอกาสที่ควรดูวันนี้</h3>
        {opps.map((o) => (
          <article key={o.opportunity_id} className="rounded-xl border border-slate-200 bg-white p-4">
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
    </div>
  );
};
