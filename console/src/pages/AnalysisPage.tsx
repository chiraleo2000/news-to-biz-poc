import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, FileCode2, Network, Radar, RefreshCw, Scale, Search, ShieldAlert } from "lucide-react";
import { AuthUser, apiFetch } from "../api";

interface GraphNode {
  id: string;
  labels: string[];
  name: string;
  bucket: string;
}

interface GraphEdge {
  from_id: string;
  rel: string;
  to_id: string;
  evidence_ids: string[];
}

interface SignalRow {
  signal_id: string;
  raw_id: string;
  title: string | null;
  signal_type: string;
  similarity_pct: number;
  known: boolean;
  domain_fit: string[];
  evidence_ids: string[];
  counter_evidence_ids: string[];
}

interface AnalysisRow {
  result_id: string;
  run_id: string;
  raw_id: string;
  title: string | null;
  schema_ver: string;
  imported_records: Array<{ record_id: string; class: string; business_type: string }>;
  regulatory_deltas: Array<{ law_id: string; section_no: string; change: string; impact_summary: string; new_text?: string }>;
}

interface ObsidianNote {
  note_id: string;
  raw_id: string;
  doc_version: number;
  filename: string;
  rel_path: string;
  markdown_content: string;
}

interface QuarantineRow {
  quarantine_id: string;
  raw_id: string;
  reason: string;
  failed_rule: string | null;
  status: string;
  created_at: string;
}

interface OpportunityCard {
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

interface SearchResult {
  query: string;
  chunks: Array<{
    chunk_id: number;
    raw_id: string;
    page: number;
    start_off: number;
    end_off: number;
    text: string;
    title: string | null;
    type: string;
    bucket: string;
    score: number;
  }>;
  graph_nodes: GraphNode[];
  internal?: Array<{ record_id: string; db_target: string; title: string | null; score: number }>;
}

export const AnalysisPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [opportunities, setOpportunities] = useState<OpportunityCard[]>([]);
  const [tab, setTab] = useState<"graph" | "signals" | "delta" | "vault">("signals");
  const [graph, setGraph] = useState<{ nodes: GraphNode[]; edges: GraphEdge[] }>({ nodes: [], edges: [] });
  const [signals, setSignals] = useState<SignalRow[]>([]);
  const [analysis, setAnalysis] = useState<AnalysisRow[]>([]);
  const [notes, setNotes] = useState<ObsidianNote[]>([]);
  const [quarantine, setQuarantine] = useState<QuarantineRow[]>([]);
  const [selectedNote, setSelectedNote] = useState<ObsidianNote | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResult, setSearchResult] = useState<SearchResult | null>(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setError(null);
    try {
      const [g, s, a, v, q, opp] = await Promise.all([
        apiFetch<{ nodes: GraphNode[]; edges: GraphEdge[] }>("/v1/pipeline/graph", actor),
        apiFetch<SignalRow[]>("/v1/pipeline/signals", actor),
        apiFetch<AnalysisRow[]>("/v1/pipeline/analysis", actor),
        apiFetch<ObsidianNote[]>("/v1/pipeline/vault", actor),
        apiFetch<QuarantineRow[]>("/v1/pipeline/quarantine", actor),
        apiFetch<{ items: OpportunityCard[] }>("/v1/opportunities", actor),
      ]);
      setGraph(g);
      setSignals(s);
      setAnalysis(a);
      setNotes(v);
      setQuarantine(q);
      setOpportunities(opp.items);
      if (v.length > 0 && !selectedNote) setSelectedNote(v[0]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load analysis");
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleHybridSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = searchQuery.trim();
    if (!trimmed) return;
    setSearching(true);
    setError(null);
    try {
      const res = await apiFetch<SearchResult>(
        `/v1/pipeline/search?q=${encodeURIComponent(trimmed)}&limit=6`,
        actor
      );
      setSearchResult(res);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Search failed");
    } finally {
      setSearching(false);
    }
  };

  const handleResolveQuarantine = async (qid: string) => {
    setError(null);
    try {
      await apiFetch(`/v1/pipeline/quarantine/${qid}/resolve`, actor, { method: "POST" });
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Resolve quarantine failed");
    }
  };

  const allDeltas = analysis.flatMap((a) =>
    (a.regulatory_deltas || []).map((d) => ({ ...d, raw_id: a.raw_id, title: a.title }))
  );
  const canEdit = actor.role === "admin" || actor.role === "user";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">สัญญาณและโอกาส</h2>
          <p className="text-sm text-slate-500">อะไรเปลี่ยน ใครได้รับผล และพาร์ทเนอร์ที่เข้ากับงานได้</p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-4 w-4" /> รีเฟรช
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>
      )}

      <div className="space-y-3" data-testid="opportunity-list">
        {opportunities.map((o) => (
          <article key={o.opportunity_id} data-testid={`opportunity-${o.opportunity_id}`} className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-lg font-semibold">{o.title}</h3>
              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs">{o.pipeline}</span>
              <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs">{o.opportunity_type}</span>
            </div>
            <dl className="mt-3 space-y-1 text-sm text-slate-700">
              <div><span className="font-medium">อะไรเปลี่ยน: </span>{o.what_changed}</div>
              <div><span className="font-medium">ใคร: </span>{o.who}</div>
              <div><span className="font-medium">ทำไมตอนนี้: </span>{o.why_now}</div>
              <div><span className="font-medium">เราช่วยได้อย่างไร: </span>{o.betimes_fit}</div>
              <div><span className="font-medium">ข้ออนุมาน: </span>{o.inference}</div>
              <div><span className="font-medium">คำถามที่ยังเปิด: </span>{o.open_question}</div>
            </dl>
            <div className="mt-3 text-sm">
              <div className="font-medium">พาร์ทเนอร์ที่เข้าได้</div>
              <ul className="mt-1 list-disc pl-5 text-slate-700">
                {o.partners.map((p) => (
                  <li key={p.name}>{p.name} — {p.why}</li>
                ))}
              </ul>
            </div>
          </article>
        ))}
      </div>

      <details className="rounded-xl border border-slate-200 bg-white p-4">
        <summary className="cursor-pointer text-sm font-medium text-slate-700">รายละเอียดการตรวจเพิ่มเติม</summary>
        <div className="mt-4 space-y-4">
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <form onSubmit={(e) => void handleHybridSearch(e)} className="flex flex-wrap items-center gap-3">
          <label htmlFor="knowledge-search-input" className="text-xs font-semibold text-slate-700">
            สืบค้นหลักฐาน (pgvector + Neo4j):
          </label>
          <input
            id="knowledge-search-input"
            type="text"
            data-testid="knowledge-search-input"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="ค้นหาคำสำคัญ เช่น Deepfake, สกมช., PDPA, SOC..."
            className="min-w-[260px] flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={searching}
            data-testid="knowledge-search-btn"
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <Search className="h-4 w-4" /> {searching ? "กำลังค้น..." : "ค้นหา Hybrid"}
          </button>
        </form>

        {searchResult && (
          <div
            data-testid="knowledge-search-results"
            className="mt-4 grid gap-4 border-t border-slate-100 pt-4 lg:grid-cols-2"
          >
            <div>
              <div className="mb-2 text-xs font-bold text-slate-700">
                Vector + Keyword Chunks ({searchResult.chunks.length} รายการ สำหรับ “{searchResult.query}”)
              </div>
              <div className="space-y-2 text-xs">
                {searchResult.chunks.map((c) => (
                  <div key={c.chunk_id} className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                    <div className="flex items-center justify-between font-mono text-[11px] text-slate-500">
                      <span>
                        {c.raw_id} · page {c.page} [{c.start_off}:{c.end_off}]
                      </span>
                      <span className="rounded bg-blue-100 px-1.5 py-0.5 font-semibold text-blue-800">
                        score {c.score}
                      </span>
                    </div>
                    <div className="mt-1 font-medium text-slate-900">{c.title || c.raw_id}</div>
                    <p className="mt-0.5 line-clamp-2 text-slate-600">{c.text}</p>
                  </div>
                ))}
                {searchResult.chunks.length === 0 && (
                  <p className="text-xs text-slate-400">ไม่พบ chunk ที่ตรงกัน</p>
                )}
              </div>
            </div>

            <div>
              <div className="mb-2 text-xs font-bold text-slate-700">
                Neo4j Graph Entities ({searchResult.graph_nodes.length} โหนด)
              </div>
              <div className="flex flex-wrap gap-2 text-xs">
                {searchResult.graph_nodes.map((gn) => (
                  <div key={gn.id} className="rounded-lg border border-purple-200 bg-purple-50/50 px-3 py-2">
                    <div className="font-mono font-bold text-purple-800">{gn.id}</div>
                    <div className="font-medium text-slate-900">{gn.name}</div>
                    <div className="text-[10px] text-slate-500">
                      {gn.labels.filter((l) => l !== "Entity").join(", ") || "Entity"} · {gn.bucket}
                    </div>
                  </div>
                ))}
                {searchResult.graph_nodes.length === 0 && (
                  <p className="text-xs text-slate-400">ไม่พบโหนดที่ตรงกันใน Neo4j</p>
                )}
              </div>
              <div className="mb-2 mt-4 text-xs font-bold text-slate-700">
                ฐานข้อมูลภายใน ({(searchResult.internal ?? []).length} รายการ)
              </div>
              <div className="space-y-1 text-xs" data-testid="knowledge-search-internal">
                {(searchResult.internal ?? []).map((h) => (
                  <div key={h.record_id} className="rounded border border-emerald-200 bg-emerald-50/50 px-3 py-1.5">
                    <span className="font-mono font-bold text-emerald-800">{h.db_target}</span> · {h.title || h.record_id}
                    <span className="ml-2 text-[10px] text-slate-500">score {h.score}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        <button
          type="button"
          data-testid="tab-step4-graph"
          onClick={() => setTab("graph")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            tab === "graph" ? "bg-purple-600 text-white" : "text-slate-600 hover:bg-slate-100"
          }`}
        >
          <Network className="h-4 w-4" /> Step 4 Neo4j Graph ({graph.nodes.length} nodes / {graph.edges.length} edges)
        </button>
        <button
          type="button"
          data-testid="tab-step6-signals"
          onClick={() => setTab("signals")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            tab === "signals" ? "bg-amber-600 text-white" : "text-slate-600 hover:bg-slate-100"
          }`}
        >
          <Radar className="h-4 w-4" /> Step 6 Signals ({signals.length})
        </button>
        <button
          type="button"
          data-testid="tab-step5-delta"
          onClick={() => setTab("delta")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            tab === "delta" ? "bg-rose-600 text-white" : "text-slate-600 hover:bg-slate-100"
          }`}
        >
          <Scale className="h-4 w-4" /> Step 5 กฎหมาย Delta ({allDeltas.length}) & Step 7 ({analysis.length})
        </button>
        <button
          type="button"
          data-testid="tab-obsidian-vault"
          onClick={() => setTab("vault")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            tab === "vault" ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"
          }`}
        >
          <FileCode2 className="h-4 w-4" /> Obsidian Vault ({notes.length} .md)
        </button>
      </div>

      {tab === "graph" && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <h3 className="mb-3 text-base font-semibold text-slate-900">โหนดใน Neo4j (Entity · Actor · Agency · Capability)</h3>
            <div className="flex flex-wrap gap-2">
              {graph.nodes.map((n) => (
                <div key={n.id} className="rounded-lg border border-purple-100 bg-purple-50/50 px-3 py-2 text-xs">
                  <div className="font-mono font-bold text-purple-800">{n.id}</div>
                  <div className="font-medium text-slate-900">{n.name}</div>
                  <div className="text-[10px] text-slate-500">
                    {n.labels.filter((l) => l !== "Entity").join(", ") || "Entity"} · {n.bucket}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <h3 className="mb-3 text-base font-semibold text-slate-900">ความสัมพันธ์ (Typed Edges + Evidence IDs)</h3>
            <div className="space-y-2 text-xs">
              {graph.edges.map((e) => (
                <div
                  key={`${e.from_id}-${e.rel}-${e.to_id}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2"
                >
                  <div className="font-mono">
                    <span className="font-bold text-slate-800">{e.from_id}</span>{" "}
                    <span className="rounded bg-slate-900 px-2 py-0.5 text-[10px] text-white">:{e.rel}</span>{" "}
                    <span className="font-bold text-blue-700">{e.to_id}</span>
                  </div>
                  <span className="font-mono text-[10px] text-slate-500">
                    {e.evidence_ids.length > 0 ? e.evidence_ids[0] : "baseline"}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === "signals" && (
        <div className="space-y-3" data-testid="signals-list">
          {signals.map((s) => (
            <div key={s.signal_id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-bold text-slate-700">{s.signal_id}</span>
                  <span className="rounded bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-900">
                    {s.signal_type}
                  </span>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                      s.known ? "bg-slate-200 text-slate-800" : "bg-emerald-100 text-emerald-700"
                    }`}
                  >
                    {s.known ? `Known (${s.similarity_pct}%)` : `Unknown Signal (${s.similarity_pct}%)`}
                  </span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {(s.domain_fit || []).map((df) => (
                    <span key={df} className="rounded bg-blue-50 px-2 py-0.5 text-xs font-medium text-blue-700">
                      Fit: {df}
                    </span>
                  ))}
                </div>
              </div>
              <div className="mt-2 font-medium text-slate-900">{s.title || s.raw_id}</div>
              {(s.counter_evidence_ids || []).length > 0 && (
                <div className="mt-2 flex items-center gap-1.5 text-xs text-rose-700">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  พบหลักฐานข้อจำกัด/โต้แย้ง: {s.counter_evidence_ids.join(", ")}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === "delta" && (
        <div className="space-y-6">
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <h3 className="mb-3 text-base font-semibold text-slate-900">Step 5: เทียบกฎหมาย / มาตรฐาน (Regulatory Delta)</h3>
              <div className="space-y-2.5">
                {allDeltas.map((d, idx) => (
                  <div key={`${d.law_id}-${d.section_no}-${idx}`} className="rounded-lg border border-rose-100 bg-rose-50/40 p-3 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-bold text-rose-900">
                        {d.law_id} · มาตรา {d.section_no}
                      </span>
                      <span className="rounded bg-rose-600 px-2 py-0.5 font-semibold uppercase text-white">
                        {d.change}
                      </span>
                    </div>
                    <div className="mt-1 font-medium text-slate-900">{d.impact_summary}</div>
                    <p className="mt-1 text-slate-600">{d.new_text}</p>
                  </div>
                ))}
                {allDeltas.length === 0 && <p className="py-4 text-xs text-slate-400">ยังไม่มีข้อมูลกฎหมาย Delta</p>}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <h3 className="mb-3 text-base font-semibold text-slate-900">Step 7: SI 3-Layer Ontology Import (core / emerging)</h3>
              <div className="space-y-2.5">
                {analysis.map((a) => (
                  <div key={a.result_id} className="rounded-lg border border-emerald-100 bg-emerald-50/40 p-3 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-bold text-slate-800">{a.result_id}</span>
                      <span className="font-mono text-slate-500">{a.schema_ver}</span>
                    </div>
                    <div className="mt-1 font-medium text-slate-900">{a.title || a.raw_id}</div>
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {(a.imported_records || []).map((ir) => (
                        <span key={ir.record_id} className="rounded border border-emerald-200 bg-white px-2 py-0.5 font-medium text-emerald-800">
                          Class: {ir.class} · {ir.business_type}
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm" data-testid="quarantine-list">
            <h3 className="mb-3 flex items-center gap-2 text-base font-semibold text-slate-900">
              <ShieldAlert className="h-4 w-4 text-amber-600" />
              Step 7 Validation Quarantine Queue ({quarantine.length})
            </h3>
            <div className="space-y-2 text-xs">
              {quarantine.map((q) => (
                <div
                  key={q.quarantine_id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50/40 px-4 py-3"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-bold text-slate-800">{q.quarantine_id}</span>
                      <span className="font-mono text-slate-600">{q.raw_id}</span>
                      {q.failed_rule && (
                        <span className="rounded bg-amber-100 px-2 py-0.5 font-mono text-amber-900">
                          {q.failed_rule}
                        </span>
                      )}
                    </div>
                    <div className="mt-1 text-slate-700">{q.reason}</div>
                  </div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`rounded-full px-2.5 py-0.5 font-semibold ${
                        q.status === "open" ? "bg-amber-200 text-amber-950" : "bg-emerald-100 text-emerald-700"
                      }`}
                    >
                      {q.status}
                    </span>
                    {q.status === "open" && (
                      <button
                        type="button"
                        disabled={!canEdit}
                        onClick={() => void handleResolveQuarantine(q.quarantine_id)}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-700 disabled:opacity-40"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" /> Resolve
                      </button>
                    )}
                  </div>
                </div>
              ))}
              {quarantine.length === 0 && (
                <p className="py-3 text-center text-xs text-slate-400">
                  ไม่มีรายการติด Quarantine — ทุก record ผ่าน 5 กฎนำเข้า SI Ontology
                </p>
              )}
            </div>
          </div>
        </div>
      )}

      {tab === "vault" && (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            {notes.map((n) => (
              <button
                key={n.note_id}
                type="button"
                onClick={() => setSelectedNote(n)}
                className={`w-full rounded-lg border p-3 text-left text-xs transition ${
                  selectedNote?.note_id === n.note_id
                    ? "border-slate-900 bg-slate-100"
                    : "border-slate-200 hover:bg-slate-50"
                }`}
              >
                <div className="font-mono font-bold text-slate-800">{n.filename}</div>
                <div className="mt-0.5 text-slate-500">{n.rel_path} · v{n.doc_version}</div>
              </button>
            ))}
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-950 p-5 text-slate-100 shadow-sm lg:col-span-2">
            <pre className="max-h-[540px] overflow-auto whitespace-pre-wrap font-mono text-xs">
              {selectedNote?.markdown_content || "เลือกไฟล์ .md เพื่อดู Obsidian Note"}
            </pre>
          </div>
        </div>
      )}
      </div>
      </details>
    </div>
  );
};
