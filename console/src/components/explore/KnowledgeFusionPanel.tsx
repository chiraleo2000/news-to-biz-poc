import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileCode2,
  GitMerge,
  Globe,
  Loader2,
  Network,
  Radar,
  RefreshCw,
  Scale,
  Search,
  Server,
  ShieldAlert,
  Sparkles,
  Target,
  TrendingUp,
} from "lucide-react";
import {
  AuthUser,
  DataAssetRow,
  FusionEdge,
  FusionNode,
  FusionPath,
  FusionResponse,
  apiFetch,
  fetchDataAssets,
  fetchFusion,
} from "../../api";
import {
  EmptyState,
  InputPreview,
  InspectLineageButton,
  KpiTile,
  Notice,
  OriginBadge,
  SourceLinkPill,
  SourceUrlLink,
  StatusPill,
  cx,
  normalizeOrigin,
  originColor,
  pick,
} from "../FoundryUI";

interface PipelineNode {
  id: string;
  labels: string[];
  name: string;
  bucket: string;
}
interface PipelineEdge {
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
    source_url?: string | null;
  }>;
  graph_nodes: PipelineNode[];
  internal?: Array<{ record_id: string; db_target: string; title: string | null; score: number }>;
}

type SubTab = "graph" | "signals" | "delta" | "vault";

const ON_PREM_BUCKETS = new Set(["presales", "postsales", "partners", "capability", "agency", "domain", "standards", "laws"]);

function nodeOrigin(n: FusionNode | PipelineNode): string {
  const rec = n as unknown as Record<string, unknown>;
  const explicit = (rec.origin as string) || (rec.data_origin as string);
  if (explicit) return normalizeOrigin(explicit);
  const labels = (n.labels ?? []).map((l) => l.toLowerCase());
  if (labels.some((l) => ["capability", "partner", "presales", "postsales", "agency"].includes(l))) return "on_prem";
  if (n.bucket && ON_PREM_BUCKETS.has(n.bucket) && labels.some((l) => l !== "entity")) return "on_prem";
  return "online";
}

const nodeName = (n: FusionNode | PipelineNode): string => (n.name as string) || n.id;

/* ------------------------------------------------------------------ constellation */

const Constellation: React.FC<{
  nodes: FusionNode[];
  edges: FusionEdge[];
  selected: string | null;
  onSelect: (id: string | null) => void;
}> = ({ nodes, edges, selected, onSelect }) => {
  const layout = useMemo(() => {
    const degree = new Map<string, number>();
    for (const e of edges) {
      degree.set(e.from_id, (degree.get(e.from_id) ?? 0) + 1);
      degree.set(e.to_id, (degree.get(e.to_id) ?? 0) + 1);
    }
    const top = [...nodes].sort((a, b) => (degree.get(b.id) ?? 0) - (degree.get(a.id) ?? 0)).slice(0, 16);
    const W = 420;
    const H = 300;
    const cx0 = W / 2;
    const cy0 = H / 2;
    const pos = new Map<string, { x: number; y: number }>();
    top.forEach((n, i) => {
      const ring = i < 6 ? 0 : 1;
      const count = ring === 0 ? Math.min(6, top.length) : top.length - 6;
      const idx = ring === 0 ? i : i - 6;
      const r = ring === 0 ? 70 : 125;
      const ang = (2 * Math.PI * idx) / Math.max(count, 1) + (ring ? Math.PI / count : 0);
      pos.set(n.id, { x: cx0 + r * 1.35 * Math.cos(ang), y: cy0 + r * Math.sin(ang) });
    });
    const shown = edges.filter((e) => pos.has(e.from_id) && pos.has(e.to_id));
    return { top, pos, shown, W, H, degree };
  }, [nodes, edges]);

  if (layout.top.length === 0) return <EmptyState>ยังไม่มีโหนดสำหรับแสดงกราฟ</EmptyState>;
  return (
    <svg viewBox={`0 0 ${layout.W} ${layout.H}`} className="h-[300px] w-full rounded-md border border-line bg-[#FAFBFD]" data-testid="graph-constellation" role="img" aria-label="Graph constellation">
      {layout.shown.map((e, i) => {
        const a = layout.pos.get(e.from_id)!;
        const b = layout.pos.get(e.to_id)!;
        const active = selected && (e.from_id === selected || e.to_id === selected);
        return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={active ? "#0F6CBD" : "#CBD0D6"} strokeWidth={active ? 1.8 : 1} opacity={selected && !active ? 0.35 : 1} />;
      })}
      {layout.top.map((n) => {
        const p = layout.pos.get(n.id)!;
        const c = originColor(nodeOrigin(n));
        const isSel = selected === n.id;
        return (
          <g key={n.id} onClick={() => onSelect(isSel ? null : n.id)} className="cursor-pointer">
            <circle cx={p.x} cy={p.y} r={isSel ? 11 : 8 + Math.min(4, (layout.degree.get(n.id) ?? 0) / 2)} fill={c.fill} stroke={c.stroke} strokeWidth={isSel ? 2.5 : 1.5} />
            <text x={p.x} y={p.y + 21} textAnchor="middle" fontSize="8.5" fill="#424242">
              {nodeName(n).length > 16 ? `${nodeName(n).slice(0, 15)}…` : nodeName(n)}
            </text>
          </g>
        );
      })}
    </svg>
  );
};

/* ------------------------------------------------------------------ panel */

export const KnowledgeFusionPanel: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [fusion, setFusion] = useState<FusionResponse | null>(null);
  const [graph, setGraph] = useState<{ nodes: PipelineNode[]; edges: PipelineEdge[] }>({ nodes: [], edges: [] });
  const [signals, setSignals] = useState<SignalRow[]>([]);
  const [analysis, setAnalysis] = useState<AnalysisRow[]>([]);
  const [notes, setNotes] = useState<ObsidianNote[]>([]);
  const [quarantine, setQuarantine] = useState<QuarantineRow[]>([]);
  const [assetIndex, setAssetIndex] = useState<Record<string, DataAssetRow>>({});
  const [selectedNote, setSelectedNote] = useState<ObsidianNote | null>(null);
  const [tab, setTab] = useState<SubTab>("graph");
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [originFilter, setOriginFilter] = useState("");
  const [nodeQuery, setNodeQuery] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResult, setSearchResult] = useState<SearchResult | null>(null);
  const [searching, setSearching] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const canEdit = actor.role === "admin" || actor.role === "user";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [g, s, a, v, q, fu, assets] = await Promise.all([
        apiFetch<{ nodes: PipelineNode[]; edges: PipelineEdge[] }>("/v1/pipeline/graph", actor),
        apiFetch<SignalRow[]>("/v1/pipeline/signals", actor),
        apiFetch<AnalysisRow[]>("/v1/pipeline/analysis", actor),
        apiFetch<ObsidianNote[]>("/v1/pipeline/vault", actor),
        apiFetch<QuarantineRow[]>("/v1/pipeline/quarantine", actor),
        fetchFusion(actor, { limit: 80 }).catch(() => null),
        fetchDataAssets(actor, { limit: 200 }).catch(() => null),
      ]);
      setGraph({ nodes: g.nodes ?? [], edges: g.edges ?? [] });
      setSignals(s ?? []);
      setAnalysis(a ?? []);
      setNotes(v ?? []);
      setQuarantine(q ?? []);
      setFusion(fu);
      const idx: Record<string, DataAssetRow> = {};
      for (const row of assets?.items ?? []) idx[row.asset_id] = row;
      setAssetIndex(idx);
      setSelectedNote((cur) => cur ?? (v && v.length > 0 ? v[0] : null));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดข้อมูลกราฟไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  }, [actor]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = searchQuery.trim();
    if (!trimmed) return;
    setSearching(true);
    setError(null);
    try {
      setSearchResult(await apiFetch<SearchResult>(`/v1/pipeline/search?q=${encodeURIComponent(trimmed)}&limit=6`, actor));
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Search failed");
    } finally {
      setSearching(false);
    }
  };

  const resolveQuarantine = async (qid: string) => {
    setError(null);
    try {
      await apiFetch(`/v1/pipeline/quarantine/${qid}/resolve`, actor, { method: "POST" });
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Resolve quarantine failed");
    }
  };

  // Prefer the fused graph (cross-domain) and fall back to the plain pipeline graph.
  const nodes: FusionNode[] = useMemo(() => (fusion && fusion.nodes.length > 0 ? fusion.nodes : (graph.nodes as unknown as FusionNode[])), [fusion, graph.nodes]);
  const edges: FusionEdge[] = useMemo(() => (fusion && fusion.edges.length > 0 ? fusion.edges : (graph.edges as unknown as FusionEdge[])), [fusion, graph.edges]);

  const visibleNodes = useMemo(() => {
    const q = nodeQuery.trim().toLowerCase();
    return nodes.filter((n) => {
      if (originFilter && nodeOrigin(n) !== originFilter) return false;
      if (!q) return true;
      return `${n.id} ${nodeName(n)} ${n.bucket ?? ""}`.toLowerCase().includes(q);
    });
  }, [nodes, originFilter, nodeQuery]);

  const visibleEdges = useMemo(() => {
    if (selectedNode) return edges.filter((e) => e.from_id === selectedNode || e.to_id === selectedNode);
    const ids = new Set(visibleNodes.map((n) => n.id));
    return edges.filter((e) => ids.has(e.from_id) || ids.has(e.to_id));
  }, [edges, selectedNode, visibleNodes]);

  const nodeById = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const allDeltas = analysis.flatMap((a) => (a.regulatory_deltas || []).map((d) => ({ ...d, raw_id: a.raw_id, title: a.title })));
  const sm = fusion?.summary;
  const paths: FusionPath[] = fusion?.fusion_paths ?? [];

  const tabBtn = (id: SubTab, testId: string, active: string, icon: React.ReactNode, label: string) => (
    <button
      type="button"
      data-testid={testId}
      onClick={() => setTab(id)}
      className={cx("f-tab", tab === id && "f-tab-active")}
      style={tab === id ? undefined : undefined}
      aria-selected={tab === id}
      data-active={active}
    >
      {icon} {label}
    </button>
  );

  return (
    <div className="space-y-4" data-testid="knowledge-fusion-panel">
      {error && <Notice tone="error">{error}</Notice>}

      {/* --- convergence banner ------------------------------------------------------- */}
      <section className="f-card overflow-hidden" data-testid="fusion-banner">
        <div className="grid items-stretch gap-0 lg:grid-cols-[1fr_auto_1.2fr_auto_1fr_auto_1fr]">
          <div className="flex flex-col justify-center gap-1 border-b border-line bg-[#EBF3FC]/60 px-4 py-3 lg:border-b-0">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-[#0F6CBD]"><Globe className="h-3.5 w-3.5" /> ข้อมูลออนไลน์</div>
            <div className="text-[12px] text-slate-600">ข่าว เว็บ RSS Agent LINE</div>
            <div className="text-[22px] font-semibold tabular-nums text-[#0F6CBD]">{sm?.online_assets ?? 0}</div>
          </div>
          <div className="hidden items-center px-1 text-slate-300 lg:flex"><ArrowRight className="h-5 w-5" /></div>
          <div className="flex flex-col justify-center gap-1 border-y border-line bg-[#F3EFFE]/70 px-4 py-3 lg:border-y-0">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-[#6B21A8]"><GitMerge className="h-3.5 w-3.5" /> กราฟความรู้ที่รวมทุกแหล่ง</div>
            <div className="text-[12px] text-slate-600">{sm?.fused_entities ?? nodes.length} เรื่องที่เกี่ยวข้อง · {sm?.cross_domain_edges ?? 0} จุดเชื่อมข้ามแหล่ง</div>
            <div className="text-[12px] text-slate-600">{sm?.active_signals ?? signals.length} สัญญาณ · {sm?.regulatory_deltas ?? allDeltas.length} ข้อกฎหมายที่เปลี่ยน</div>
          </div>
          <div className="hidden items-center px-1 text-slate-300 lg:flex"><ArrowRight className="h-5 w-5 rotate-180" /></div>
          <div className="flex flex-col justify-center gap-1 border-b border-line bg-[#E6F4EA]/70 px-4 py-3 lg:border-b-0">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-[#107C41]"><Server className="h-3.5 w-3.5" /> คลังภายในองค์กร</div>
            <div className="text-[12px] text-slate-600">8 คลังความรู้ภายใน</div>
            <div className="text-[22px] font-semibold tabular-nums text-[#107C41]">{sm?.on_prem_assets ?? 0}</div>
          </div>
          <div className="hidden items-center px-1 text-slate-300 lg:flex"><ArrowRight className="h-5 w-5" /></div>
          <div className="flex flex-col justify-center gap-1 bg-[#FFF4CE]/50 px-4 py-3">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-[#8A5100]"><TrendingUp className="h-3.5 w-3.5" /> โอกาสและแนวโน้ม</div>
            <div className="text-[22px] font-semibold tabular-nums text-[#8A5100]">{sm?.opportunities_total ?? 0}</div>
            <div className="flex flex-wrap gap-1">
              {Object.entries(sm?.opportunities_by_type ?? {}).slice(0, 3).map(([k, v]) => (
                <span key={k} className="f-pill border-[#F5DE9A] bg-white text-[#8A5100]">{k} {v}</span>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* --- fusion paths ------------------------------------------------------------- */}
      <section className="space-y-2" data-testid="fusion-paths">
        <div className="flex items-center justify-between">
          <h3 className="flex items-center gap-2 text-[14px] font-semibold"><Sparkles className="h-4 w-4 text-[#6B21A8]" /> เส้นทางจากข้อมูลดิบสู่โอกาส (Input → Output)</h3>
          <button type="button" className="f-btn f-btn-sm" onClick={() => void load()}>
            <RefreshCw className={cx("h-3 w-3", loading && "animate-spin")} /> รีเฟรช
          </button>
        </div>
        {paths.length === 0 ? (
          <EmptyState>ยังไม่มีเส้นทางที่เชื่อมครบ — เมื่อมีข่าวเข้ามา ระบบจะจับสัญญาณ เชื่อมกราฟ จับคู่ความสามารถภายใน และสรุปเป็นโอกาสให้เอง</EmptyState>
        ) : (
          <div className="grid gap-3">
            {paths.slice(0, 6).map((p, i) => {
              const hops = (p.hops ?? []).map((h) => (typeof h === "string" ? h : pick(h as Record<string, unknown>, "name", "id", "label"))).filter(Boolean);
              const matches = p.on_prem_matches ?? [];
              const rawId = p.raw_id ?? "";
              return (
                <article key={p.path_id ?? i} className="f-card-pad" data-testid={`fusion-path-${p.path_id ?? i}`}>
                  <div className="grid gap-2 md:grid-cols-[minmax(0,1fr)_170px_minmax(0,1fr)] md:items-stretch">
                    <div className="flex min-w-0 flex-col rounded-md border border-[#B4D6FA] bg-[#F4F9FE] p-3" data-testid={`fusion-input-${p.path_id ?? i}`}>
                      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide text-[#0F6CBD]">
                        <Globe className="h-3.5 w-3.5" /> Input · ข้อมูลดิบต้นฉบับ
                      </div>
                      <div className="mt-1 line-clamp-2 text-[13px] font-semibold text-slate-900">{p.title || rawId || "ข่าวออนไลน์"}</div>
                      <InputPreview text={p.input_preview} lines={3} className="mt-0.5" />
                      <div className="mt-2 space-y-1.5">
                        {p.source_url ? <SourceUrlLink url={p.source_url} kind={p.source_url_kind} /> : <span className="text-[11px] text-slate-400">ไม่มีลิงก์ภายนอก</span>}
                        {rawId && <InspectLineageButton kind="online" id={rawId} label="ดูข้อมูลดิบและที่มา" testId={`fusion-trace-${rawId}`} />}
                      </div>
                    </div>
                    <div className="flex min-w-0 flex-row flex-wrap items-center justify-center gap-1 md:flex-col md:flex-nowrap">
                      <ArrowRight className="h-4 w-4 rotate-90 text-slate-300 md:rotate-0" />
                      <span className="f-pill max-w-full border-[#F5DE9A] bg-[#FFF4CE] text-[#8A5100]"><Radar className="h-3 w-3 shrink-0" /> <span className="truncate">{p.signal_type || p.signal_id || "สัญญาณ"}</span></span>
                      <span className="f-pill max-w-full border-[#DDD6FE] bg-[#F3EFFE] text-[#6B21A8]" title={hops.join(" → ")}><Network className="h-3 w-3 shrink-0" /> <span className="truncate">{hops.length > 0 ? `เชื่อม ${hops.length} จุดในกราฟ` : "เชื่อมกราฟ"}</span></span>
                      <span className="text-[10px] text-slate-400">ระบบเชื่อมให้อัตโนมัติ</span>
                      <ArrowRight className="h-4 w-4 rotate-90 text-slate-300 md:rotate-0" />
                    </div>
                    <div className="flex min-w-0 flex-col rounded-md border border-[#A7D7B9] bg-[#F1F9F4] p-3" data-testid={`fusion-output-${p.path_id ?? i}`}>
                      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide text-[#107C41]">
                        <Target className="h-3.5 w-3.5" /> Output · ผลที่ได้
                      </div>
                      <div className="mt-1 text-[13px] font-semibold text-slate-900">
                        {p.opportunity_title || p.opportunity_id || <span className="font-normal text-slate-500">รอระบบสรุปเป็นโอกาส</span>}
                      </div>
                      <div className="mt-1.5 text-[11px] text-slate-500">ความสามารถ/ข้อมูลภายในที่ตรงกัน</div>
                      <div className="mt-1 flex flex-wrap gap-1">
                        {matches.length === 0 ? (
                          <span className="text-[11px] text-slate-400">ยังไม่พบรายการที่ตรง</span>
                        ) : (
                          matches.slice(0, 3).map((m, j) => (
                            <span key={j} className="f-pill border-[#A7D7B9] bg-white text-[#107C41]">
                              <Server className="h-3 w-3" /> {pick(m, "title", "name", "record_id")}
                            </span>
                          ))
                        )}
                      </div>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* --- hybrid search + inspection ---------------------------------------------- */}
      <section className="f-card-pad space-y-3" data-testid="fusion-inspection">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            className="inline-flex items-center gap-2 text-[14px] font-semibold text-slate-900 hover:text-[#0F6CBD]"
            onClick={() => searchRef.current?.focus()}
          >
            <Search className="h-4 w-4 text-[#0F6CBD]" />
            รายละเอียดการตรวจเพิ่มเติม
          </button>
          <span className="text-[11px] text-slate-500">Hybrid Search (FTS + pgvector + RRF) · Neo4j · ฐานภายใน</span>
        </div>
        <form onSubmit={(e) => void handleSearch(e)} className="flex flex-wrap items-center gap-2">
          <label htmlFor="knowledge-search-input" className="text-[12px] font-semibold text-slate-700">สืบค้นหลักฐาน (pgvector + Neo4j):</label>
          <input
            id="knowledge-search-input"
            ref={searchRef}
            type="text"
            data-testid="knowledge-search-input"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="ค้นหาคำสำคัญ เช่น Deepfake, สกมช., PDPA, SOC..."
            className="f-input min-w-[260px] flex-1"
          />
          <button type="submit" disabled={searching} data-testid="knowledge-search-btn" className="f-btn-primary">
            {searching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />} {searching ? "กำลังค้น..." : "ค้นหา Hybrid"}
          </button>
        </form>

        {searchResult && (
          <div data-testid="knowledge-search-results" className="grid gap-4 border-t border-line pt-3 lg:grid-cols-2">
            <div>
              <div className="mb-2 text-[12px] font-semibold text-slate-700">
                Vector + Keyword Chunks ({searchResult.chunks.length} รายการ สำหรับ “{searchResult.query}”)
              </div>
              <div className="space-y-2 text-xs">
                {searchResult.chunks.map((c) => {
                  const src = c.source_url ?? assetIndex[c.raw_id]?.source_url ?? null;
                  return (
                    <div key={c.chunk_id} className="rounded-md border border-line bg-[#FAFBFD] p-2.5">
                      <div className="flex items-center justify-between gap-2 font-mono text-[11px] text-slate-500">
                        <span>{c.raw_id} · page {c.page} [{c.start_off}:{c.end_off}]</span>
                        <span className="rounded bg-[#EBF3FC] px-1.5 py-0.5 font-semibold text-[#0F6CBD]">score {c.score}</span>
                      </div>
                      <div className="mt-1 font-medium text-slate-900">{c.title || c.raw_id}</div>
                      <p className="mt-0.5 line-clamp-2 text-slate-600">{c.text}</p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                        <SourceLinkPill url={src} />
                        <InspectLineageButton kind="online" id={c.raw_id} />
                      </div>
                    </div>
                  );
                })}
                {searchResult.chunks.length === 0 && <p className="text-xs text-slate-400">ไม่พบ chunk ที่ตรงกัน</p>}
              </div>
            </div>
            <div>
              <div className="mb-2 text-[12px] font-semibold text-slate-700">Neo4j Graph Entities ({searchResult.graph_nodes.length} โหนด)</div>
              <div className="flex flex-wrap gap-2 text-xs">
                {searchResult.graph_nodes.map((gn) => {
                  const c = originColor(nodeOrigin(gn));
                  return (
                    <div key={gn.id} className="rounded-md border px-3 py-2" style={{ borderColor: c.stroke, background: c.fill }}>
                      <div className="font-mono font-bold" style={{ color: c.text }}>{gn.id}</div>
                      <div className="font-medium text-slate-900">{gn.name}</div>
                      <div className="text-[10px] text-slate-500">{(gn.labels ?? []).filter((l) => l !== "Entity").join(", ") || "Entity"} · {gn.bucket}</div>
                    </div>
                  );
                })}
                {searchResult.graph_nodes.length === 0 && <p className="text-xs text-slate-400">ไม่พบโหนดที่ตรงกันใน Neo4j</p>}
              </div>
              <div className="mb-2 mt-4 text-[12px] font-semibold text-slate-700">ฐานข้อมูลภายใน ({(searchResult.internal ?? []).length} รายการ)</div>
              <div className="space-y-1 text-xs" data-testid="knowledge-search-internal">
                {(searchResult.internal ?? []).map((h) => (
                  <div key={h.record_id} className="flex flex-wrap items-center gap-2 rounded-md border border-[#A7D7B9] bg-[#E6F4EA]/50 px-3 py-1.5">
                    <OriginBadge origin="on_prem" compact />
                    <span className="font-mono font-bold text-[#107C41]">{h.db_target}</span> · {h.title || h.record_id}
                    <span className="text-[10px] text-slate-500">score {h.score}</span>
                    <InspectLineageButton kind="on_prem" id={h.record_id} className="ml-auto" />
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        <div className="flex flex-wrap gap-1 border-b border-line">
          {tabBtn("graph", "tab-step4-graph", "graph", <Network className="h-4 w-4" />, `ความเชื่อมโยง (${nodes.length} เรื่อง / ${edges.length} เส้น)`)}
          {tabBtn("signals", "tab-step6-signals", "signals", <Radar className="h-4 w-4" />, `สัญญาณที่จับได้ (${signals.length})`)}
          {tabBtn("delta", "tab-step5-delta", "delta", <Scale className="h-4 w-4" />, `กฎหมายที่เปลี่ยน (${allDeltas.length}) · ผลวิเคราะห์ (${analysis.length})`)}
          {tabBtn("vault", "tab-obsidian-vault", "vault", <FileCode2 className="h-4 w-4" />, `โน้ตสรุป (${notes.length})`)}
        </div>

        {/* ---- Step 4: Graph Explorer ---- */}
        {tab === "graph" && (
          <div className="space-y-3" data-testid="graph-explorer">
            <div className="grid gap-3 sm:grid-cols-4">
              <KpiTile label="Entities" value={sm?.fused_entities ?? nodes.length} />
              <KpiTile label="Cross-domain edges" value={sm?.cross_domain_edges ?? 0} tone="info" />
              <KpiTile label="Active signals" value={sm?.active_signals ?? signals.length} tone="warning" />
              <KpiTile label="Regulatory deltas" value={sm?.regulatory_deltas ?? allDeltas.length} tone="error" />
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              <div className="space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  <h4 className="text-[13px] font-semibold">Graph Explorer — โหนด (Entity · Actor · Agency · Capability)</h4>
                  <select className="f-select ml-auto" value={originFilter} onChange={(e) => setOriginFilter(e.target.value)} data-testid="graph-origin-filter">
                    <option value="">ทุก Origin</option>
                    <option value="online">Online</option>
                    <option value="on_prem">On-Premises</option>
                    <option value="hybrid">Hybrid</option>
                  </select>
                  <input className="f-input w-40" placeholder="กรองโหนด…" value={nodeQuery} onChange={(e) => setNodeQuery(e.target.value)} />
                </div>
                <Constellation nodes={visibleNodes} edges={edges} selected={selectedNode} onSelect={setSelectedNode} />
                <div className="flex max-h-56 flex-wrap gap-1.5 overflow-y-auto">
                  {visibleNodes.map((n) => {
                    const c = originColor(nodeOrigin(n));
                    const sel = selectedNode === n.id;
                    return (
                      <button
                        key={n.id}
                        type="button"
                        onClick={() => setSelectedNode(sel ? null : n.id)}
                        title={`${n.id} · ${n.bucket ?? ""}`}
                        className="rounded-md border px-2 py-1 text-left text-[11px] leading-tight"
                        style={{ borderColor: c.stroke, background: sel ? c.stroke : c.fill, color: sel ? "#fff" : c.text }}
                      >
                        <div className="font-mono text-[10px] font-bold opacity-90">{n.id}</div>
                        <div className="font-medium">{nodeName(n)}</div>
                      </button>
                    );
                  })}
                  {visibleNodes.length === 0 && <EmptyState>ไม่พบโหนด</EmptyState>}
                </div>
                <div className="flex items-center gap-3 text-[11px] text-slate-500">
                  <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-[#0F6CBD]" /> Online</span>
                  <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-[#107C41]" /> On-Prem</span>
                  <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-[#6B21A8]" /> Hybrid</span>
                </div>
              </div>
              <div className="space-y-2">
                <h4 className="text-[13px] font-semibold">
                  ความสัมพันธ์ (Typed Edges + Evidence IDs)
                  {selectedNode && (
                    <button type="button" className="ml-2 text-[11px] font-normal text-[#0F6CBD] underline" onClick={() => setSelectedNode(null)}>
                      ล้างตัวกรอง “{nodeName(nodeById.get(selectedNode) ?? ({ id: selectedNode } as FusionNode))}”
                    </button>
                  )}
                </h4>
                <div className="max-h-[470px] space-y-1.5 overflow-y-auto text-xs">
                  {visibleEdges.map((e, i) => {
                    const ev = e.evidence_ids ?? [];
                    return (
                      <div key={`${e.from_id}-${e.rel}-${e.to_id}-${i}`} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line bg-[#FAFBFD] px-3 py-2">
                        <div className="font-mono">
                          <button type="button" className="font-bold text-slate-800 hover:text-[#0F6CBD]" onClick={() => setSelectedNode(e.from_id)}>{e.from_id}</button>{" "}
                          <span className="rounded bg-[#0F6CBD] px-1.5 py-0.5 text-[10px] text-white">:{e.rel}</span>{" "}
                          <button type="button" className="font-bold text-[#0F6CBD] hover:underline" onClick={() => setSelectedNode(e.to_id)}>{e.to_id}</button>
                          {e.cross_domain && <StatusPill tone="info" className="ml-2">cross-domain</StatusPill>}
                        </div>
                        <span className="font-mono text-[10px] text-slate-500" title={ev.join(", ")}>{ev.length > 0 ? ev[0] : "baseline"}{ev.length > 1 ? ` +${ev.length - 1}` : ""}</span>
                      </div>
                    );
                  })}
                  {visibleEdges.length === 0 && <EmptyState>ไม่มีความสัมพันธ์</EmptyState>}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* ---- Step 6: signals ---- */}
        {tab === "signals" && (
          <div className="space-y-2" data-testid="signals-list">
            {signals.length === 0 && <EmptyState>ยังไม่พบสัญญาณ</EmptyState>}
            {signals.map((s) => {
              const asset = assetIndex[s.raw_id];
              return (
                <div key={s.signal_id} className="rounded-md border border-line bg-white p-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-xs font-bold text-slate-700">{s.signal_id}</span>
                      <span className="f-pill border-[#F5DE9A] bg-[#FFF4CE] text-[#8A5100]">{s.signal_type}</span>
                      <StatusPill tone={s.known ? "neutral" : "healthy"}>{s.known ? `Known (${s.similarity_pct}%)` : `Unknown Signal (${s.similarity_pct}%)`}</StatusPill>
                      <OriginBadge origin={asset?.data_origin ?? "online"} compact />
                      {asset?.channel && <span className="f-pill border-slate-200 bg-[#F0F2F5] text-slate-600">{asset.channel}</span>}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {(s.domain_fit || []).map((df) => (
                        <span key={df} className="f-pill border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]">Fit: {df}</span>
                      ))}
                    </div>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <span className="font-medium text-slate-900">{s.title || s.raw_id}</span>
                    <SourceLinkPill url={asset?.source_url} fileName={asset?.ingestion_method === "upload" ? asset.title : null} minioKey={asset?.minio_keys?.[0]} />
                    <InspectLineageButton kind="online" id={s.raw_id} />
                  </div>
                  {(s.counter_evidence_ids || []).length > 0 && (
                    <div className="mt-2 flex items-center gap-1.5 text-xs text-[#C50F1F]">
                      <AlertTriangle className="h-3.5 w-3.5" /> พบหลักฐานข้อจำกัด/โต้แย้ง: {s.counter_evidence_ids.join(", ")}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* ---- Step 5 + 7 ---- */}
        {tab === "delta" && (
          <div className="space-y-4">
            <div className="grid gap-4 lg:grid-cols-2">
              <div className="f-card-pad">
                <h3 className="mb-3 text-[14px] font-semibold">Step 5: เทียบกฎหมาย / มาตรฐาน (Regulatory Delta)</h3>
                <div className="space-y-2">
                  {allDeltas.map((d, idx) => (
                    <div key={`${d.law_id}-${d.section_no}-${idx}`} className="rounded-md border border-[#F4B6BB] bg-[#FDE7E9]/40 p-3 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-mono font-bold text-[#C50F1F]">{d.law_id} · มาตรา {d.section_no}</span>
                        <span className="rounded bg-[#C50F1F] px-2 py-0.5 font-semibold uppercase text-white">{d.change}</span>
                      </div>
                      <div className="mt-1 font-medium text-slate-900">{d.impact_summary}</div>
                      <p className="mt-1 text-slate-600">{d.new_text}</p>
                    </div>
                  ))}
                  {allDeltas.length === 0 && <p className="py-4 text-xs text-slate-400">ยังไม่มีข้อมูลกฎหมาย Delta</p>}
                </div>
              </div>
              <div className="f-card-pad">
                <h3 className="mb-3 text-[14px] font-semibold">Step 7: SI 3-Layer Ontology Import (core / emerging)</h3>
                <div className="space-y-2">
                  {analysis.map((a) => (
                    <div key={a.result_id} className="rounded-md border border-[#A7D7B9] bg-[#E6F4EA]/40 p-3 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-mono font-bold text-slate-800">{a.result_id}</span>
                        <span className="font-mono text-slate-500">{a.schema_ver}</span>
                      </div>
                      <div className="mt-1 font-medium text-slate-900">{a.title || a.raw_id}</div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {(a.imported_records || []).map((ir) => (
                          <span key={ir.record_id} className="rounded border border-[#A7D7B9] bg-white px-2 py-0.5 font-medium text-[#107C41]">Class: {ir.class} · {ir.business_type}</span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
            <div className="f-card-pad" data-testid="quarantine-list">
              <h3 className="mb-3 flex items-center gap-2 text-[14px] font-semibold">
                <ShieldAlert className="h-4 w-4 text-[#8A5100]" /> Step 7 Validation Quarantine Queue ({quarantine.length})
              </h3>
              <div className="space-y-2 text-xs">
                {quarantine.map((q) => (
                  <div key={q.quarantine_id} className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[#F5DE9A] bg-[#FFF4CE]/40 px-4 py-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-bold text-slate-800">{q.quarantine_id}</span>
                        <span className="font-mono text-slate-600">{q.raw_id}</span>
                        {q.failed_rule && <span className="rounded bg-[#FFF4CE] px-2 py-0.5 font-mono text-[#8A5100]">{q.failed_rule}</span>}
                      </div>
                      <div className="mt-1 text-slate-700">{q.reason}</div>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusPill tone={q.status === "open" ? "warning" : "healthy"}>{q.status}</StatusPill>
                      {q.status === "open" && (
                        <button type="button" disabled={!canEdit} onClick={() => void resolveQuarantine(q.quarantine_id)} className="f-btn-primary f-btn-sm">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Resolve
                        </button>
                      )}
                    </div>
                  </div>
                ))}
                {quarantine.length === 0 && <p className="py-3 text-center text-xs text-slate-400">ไม่มีรายการติด Quarantine — ทุก record ผ่าน 5 กฎนำเข้า SI Ontology</p>}
              </div>
            </div>
          </div>
        )}

        {/* ---- Obsidian ---- */}
        {tab === "vault" && (
          <div className="grid gap-4 lg:grid-cols-3">
            <div className="max-h-[540px] space-y-2 overflow-y-auto rounded-md border border-line bg-white p-3">
              {notes.map((n) => (
                <button
                  key={n.note_id}
                  type="button"
                  onClick={() => setSelectedNote(n)}
                  className={cx("w-full rounded-md border p-3 text-left text-xs transition", selectedNote?.note_id === n.note_id ? "border-[#0F6CBD] bg-[#EBF3FC]" : "border-line hover:bg-[#FAFBFD]")}
                >
                  <div className="font-mono font-bold text-slate-800">{n.filename}</div>
                  <div className="mt-0.5 text-slate-500">{n.rel_path} · v{n.doc_version}</div>
                </button>
              ))}
              {notes.length === 0 && <EmptyState>ยังไม่มีโน้ต</EmptyState>}
            </div>
            <div className="rounded-md border border-line bg-[#1B1F27] p-5 text-slate-100 lg:col-span-2">
              <pre className="max-h-[540px] overflow-auto whitespace-pre-wrap font-mono text-xs">{selectedNote?.markdown_content || "เลือกไฟล์ .md เพื่อดู Obsidian Note"}</pre>
            </div>
          </div>
        )}
      </section>
    </div>
  );
};
