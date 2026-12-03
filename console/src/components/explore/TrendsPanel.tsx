import React, { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowDownRight, ArrowUpRight, Loader2, Plus, RefreshCw, Search, Sparkles, TrendingUp } from "lucide-react";
import { AuthUser, EmergingTerm, TrendItem, TrendsResponse, addKeyword, fetchTrends } from "../../api";
import { BUCKET_LABELS } from "../../constants";
import { EmptyState, InputPreview, InspectLineageButton, KpiTile, Notice, SourceLinkPill, StatusPill, cx } from "../FoundryUI";

const WINDOWS: Array<{ days: number; label: string }> = [
  { days: 7, label: "7 วัน" },
  { days: 30, label: "30 วัน" },
  { days: 0, label: "ทั้งหมด" },
];

const CATEGORIES: Array<{ id: string; label: string }> = [
  { id: "all", label: "ทั้งหมด" },
  { id: "technology", label: "เทคโนโลยี" },
  { id: "market", label: "ตลาด" },
  { id: "policy", label: "นโยบาย" },
];

const CAT_TH: Record<string, string> = { technology: "เทคโนโลยี", market: "ตลาด", policy: "นโยบาย" };

const CAT_CLASS: Record<string, string> = {
  technology: "border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]",
  market: "border-[#A7D7B9] bg-[#E6F4EA] text-[#107C41]",
  policy: "border-[#DDD6FE] bg-[#F3EFFE] text-[#6B21A8]",
};

type Selection = { kind: "trend"; term: string } | { kind: "emerging"; term: string } | null;

export const TrendsPanel: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [windowDays, setWindowDays] = useState(30);
  const [category, setCategory] = useState("all");
  const [filter, setFilter] = useState("");
  const [data, setData] = useState<TrendsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [selection, setSelection] = useState<Selection>(null);
  const [adding, setAdding] = useState(false);
  const canEdit = actor.role !== "viewer";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await fetchTrends(actor, { window_days: windowDays, category, limit: 30 }));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลด Trending Words ไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  }, [actor, windowDays, category]);

  useEffect(() => {
    void load();
  }, [load]);

  const items = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return (data?.items ?? []).filter((t) => !q || t.term.toLowerCase().includes(q));
  }, [data, filter]);

  const maxMentions = Math.max(1, ...items.map((t) => t.mention_count));
  const emerging: EmergingTerm[] = data?.emerging_candidates ?? [];

  // keep a valid selection
  useEffect(() => {
    if (selection) return;
    if (items[0]) setSelection({ kind: "trend", term: items[0].term });
  }, [items, selection]);

  const selectedTrend: TrendItem | undefined =
    selection?.kind === "trend" ? data?.items.find((t) => t.term === selection.term) : undefined;
  const selectedEmerging: EmergingTerm | undefined =
    selection?.kind === "emerging" ? emerging.find((t) => t.term === selection.term) : undefined;
  const current = selectedTrend ?? selectedEmerging;
  const currentRegistered = selectedTrend?.is_registered_keyword ?? false;
  const currentBuckets = (current?.buckets as string[] | undefined) ?? [];
  const articles = current?.sample_articles ?? [];

  const addToRegistry = async () => {
    if (!current) return;
    setAdding(true);
    setError(null);
    try {
      await addKeyword(actor, current.term, currentBuckets[0] || "technology");
      setNotice(`เพิ่ม “${current.term}” เข้าทะเบียนคำสำคัญแล้ว`);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "เพิ่มคำสำคัญไม่สำเร็จ");
    } finally {
      setAdding(false);
    }
  };

  const totals = data?.category_totals ?? {};
  const bucketTotal = Math.max(1, ...(data?.bucket_breakdown ?? []).map((b) => b.count));

  return (
    <div className="space-y-4" data-testid="trends-panel">
      <div className="f-card flex flex-wrap items-center gap-3 px-3 py-2">
        <div className="flex items-center gap-1">
          {WINDOWS.map((w) => (
            <button
              key={w.days}
              type="button"
              data-testid={`trend-window-${w.days}`}
              onClick={() => setWindowDays(w.days)}
              className={cx("rounded-md px-2.5 py-1 text-[12px] font-medium", windowDays === w.days ? "bg-[#EBF3FC] text-[#0F6CBD]" : "text-slate-600 hover:bg-slate-100")}
            >
              {w.label}
            </button>
          ))}
        </div>
        <div className="h-5 w-px bg-line" />
        <div className="flex flex-wrap items-center gap-1">
          {CATEGORIES.map((c) => (
            <button
              key={c.id}
              type="button"
              data-testid={`trend-category-${c.id}`}
              onClick={() => setCategory(c.id)}
              className={cx("f-pill cursor-pointer", category === c.id ? "border-[#0F6CBD] bg-[#0F6CBD] text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50")}
            >
              {c.label}
              {c.id !== "all" && totals[c.id] !== undefined && <span className="opacity-80"> {totals[c.id]}</span>}
            </button>
          ))}
        </div>
        <div className="relative ml-auto w-full max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
          <input data-testid="trend-search-input" className="f-input pl-8" placeholder="กรองคำ…" value={filter} onChange={(e) => setFilter(e.target.value)} />
        </div>
        <button type="button" className="f-btn" onClick={() => void load()} aria-label="รีเฟรช">
          <RefreshCw className={cx("h-3.5 w-3.5", loading && "animate-spin")} />
        </button>
      </div>

      {error && <Notice tone="error">{error}</Notice>}
      {notice && <Notice tone="success" onClose={() => setNotice(null)} testId="trend-notice">{notice}</Notice>}

      <div className="grid gap-4 xl:grid-cols-[1.35fr_1fr]">
        {/* Leaderboard */}
        <section className="f-card overflow-hidden">
          <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
            <h3 className="flex items-center gap-2 text-[13px] font-semibold"><TrendingUp className="h-4 w-4 text-[#0F6CBD]" /> คำที่กำลังมาแรง (เทคโนโลยี และตลาด)</h3>
            <span className="text-[11px] text-slate-500">
              {(data?.window_days ?? windowDays) === 0 ? "ทุกช่วงเวลา" : `ย้อนหลัง ${data?.window_days ?? windowDays} วัน`}
            </span>
          </div>
          {loading && !data && <div className="flex items-center gap-2 p-5 text-[13px] text-slate-500"><Loader2 className="h-4 w-4 animate-spin" /> กำลังโหลด…</div>}
          {data && items.length === 0 && <div className="p-4"><EmptyState>ยังไม่มีคำที่มาแรงในช่วงเวลานี้ — ระบบจะนับให้เองเมื่อมีข่าวใหม่เข้ามา</EmptyState></div>}
          <ol className="divide-y divide-slate-100" data-testid="trend-leaderboard">
            {items.map((t, i) => {
              const sel = selection?.kind === "trend" && selection.term === t.term;
              const up = t.momentum_pct >= 0;
              return (
                <li key={t.term}>
                  <button
                    type="button"
                    data-testid={`trend-row-${t.term}`}
                    onClick={() => setSelection({ kind: "trend", term: t.term })}
                    className={cx("w-full px-4 py-2.5 text-left hover:bg-[#FAFBFD]", sel && "bg-[#EBF3FC]/70")}
                  >
                    <div className="flex items-center gap-2">
                      <span className="w-5 text-right font-mono text-[11px] text-slate-400">{i + 1}</span>
                      <span className="text-[14px] font-semibold text-slate-900">{t.term}</span>
                      <span className={cx("f-pill", CAT_CLASS[t.category] ?? "border-slate-200 bg-[#F0F2F5] text-slate-600")}>{CAT_TH[t.category] ?? t.category}</span>
                      {t.is_registered_keyword ? <StatusPill tone="healthy">อยู่ในทะเบียน</StatusPill> : <StatusPill tone="warning">คำใหม่</StatusPill>}
                      <span className={cx("ml-auto inline-flex items-center gap-0.5 text-[12px] font-semibold tabular-nums", up ? "text-[#107C41]" : "text-[#C50F1F]")}>
                        {up ? <ArrowUpRight className="h-3.5 w-3.5" /> : <ArrowDownRight className="h-3.5 w-3.5" />}
                        {t.momentum_pct > 0 ? "+" : ""}{Math.round(t.momentum_pct)}%
                      </span>
                    </div>
                    <div className="mt-1.5 flex items-center gap-3">
                      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[#F0F2F5]">
                        <div className="h-full rounded-full bg-[#0F6CBD]" style={{ width: `${Math.max(3, (t.mention_count / maxMentions) * 100)}%` }} />
                      </div>
                      <div className="flex shrink-0 items-center gap-3 text-[11px] tabular-nums text-slate-600">
                        <span>พูดถึง <b>{t.mention_count}</b> ครั้ง</span>
                        <span>7 วันล่าสุด <b>{t.recent_7d_count}</b></span>
                        <span>สัญญาณ <b>{t.signal_count}</b></span>
                        <span>โอกาส <b>{t.opportunity_count}</b></span>
                      </div>
                    </div>
                  </button>
                </li>
              );
            })}
          </ol>
        </section>

        {/* Inspector */}
        <div className="space-y-4">
          <section className="f-card-pad space-y-3" data-testid="trend-inspector">
            <div className="flex items-center justify-between">
              <h3 className="f-section-title">รายละเอียดของคำ และข่าวต้นทางที่ใช้นับ</h3>
              {selection?.kind === "emerging" && <StatusPill tone="warning">คำใหม่ที่น่าจับตา</StatusPill>}
            </div>
            {!current && <EmptyState>เลือกคำจากตารางด้านซ้าย</EmptyState>}
            {current && (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[18px] font-semibold">{current.term}</span>
                  {!currentRegistered && (
                    <button type="button" className="f-btn-primary f-btn-sm ml-auto" disabled={!canEdit || adding} onClick={() => void addToRegistry()} data-testid="trend-add-keyword-btn">
                      {adding ? <Loader2 className="h-3 w-3 animate-spin" /> : <Plus className="h-3 w-3" />} เพิ่มเข้าทะเบียนคำสำคัญ
                    </button>
                  )}
                  {currentRegistered && <StatusPill tone="healthy">อยู่ในทะเบียนแล้ว</StatusPill>}
                </div>
                {currentBuckets.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {currentBuckets.map((b) => (
                      <span key={b} className="f-pill border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]">{BUCKET_LABELS[b] || b}</span>
                    ))}
                  </div>
                )}
                <div>
                  <div className="f-section-title mb-1.5">ข่าวต้นทางที่พูดถึงคำนี้ ({articles.length}) — คลิกเพื่อตรวจต้นฉบับ</div>
                  <div className="space-y-2">
                    {articles.length === 0 && <div className="text-[12px] text-slate-400">ไม่มีบทความตัวอย่าง</div>}
                    {articles.map((a) => (
                      <div key={a.raw_id} className="rounded-md border border-line px-3 py-2">
                        <div className="line-clamp-2 text-[13px] font-medium text-slate-900">{a.title}</div>
                        <InputPreview text={a.snippet} className="mt-0.5" testId={`trend-snippet-${a.raw_id}`} />
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          <SourceLinkPill url={a.source_url} />
                          {a.source_url && a.source_url_kind === "hub" && <span className="text-[10px] text-slate-400">หน้าสรุปของแหล่งข่าว</span>}
                          <InspectLineageButton kind="online" id={a.raw_id} />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </>
            )}
          </section>

          <section className="f-card-pad">
            <h3 className="f-section-title mb-2">สัดส่วนตามหมวดข้อมูล</h3>
            <div className="space-y-1.5">
              {(data?.bucket_breakdown ?? []).length === 0 && <div className="text-[12px] text-slate-400">—</div>}
              {(data?.bucket_breakdown ?? []).map((b) => (
                <div key={b.bucket} className="flex items-center gap-2 text-[12px]">
                  <span className="w-24 shrink-0 truncate text-slate-600">{BUCKET_LABELS[b.bucket] || b.bucket}</span>
                  <div className="h-2 flex-1 overflow-hidden rounded-full bg-[#F0F2F5]">
                    <div className="h-full rounded-full bg-[#0F6CBD]/80" style={{ width: `${(b.count / bucketTotal) * 100}%` }} />
                  </div>
                  <span className="w-8 text-right tabular-nums text-slate-700">{b.count}</span>
                </div>
              ))}
            </div>
          </section>

          <section className="f-card-pad" data-testid="emerging-candidates">
            <h3 className="f-section-title mb-2 flex items-center gap-1.5"><Sparkles className="h-3.5 w-3.5 text-[#8A5100]" /> คำใหม่ที่น่าจับตา ({emerging.length})</h3>
            <div className="flex flex-wrap gap-1.5">
              {emerging.length === 0 && <div className="text-[12px] text-slate-400">ยังไม่มีคำใหม่ที่น่าสนใจ</div>}
              {emerging.map((t) => (
                <button
                  key={t.term}
                  type="button"
                  onClick={() => setSelection({ kind: "emerging", term: t.term })}
                  className={cx("f-pill cursor-pointer", selection?.kind === "emerging" && selection.term === t.term ? "border-[#8A5100] bg-[#FFF4CE] text-[#8A5100]" : "border-[#F5DE9A] bg-white text-[#8A5100] hover:bg-[#FFF4CE]")}
                >
                  {t.term}
                  {typeof t.mention_count === "number" && <span className="opacity-70"> ×{t.mention_count}</span>}
                </button>
              ))}
            </div>
          </section>

          <div className="grid grid-cols-3 gap-3">
            {["technology", "market", "policy"].map((c) => (
              <KpiTile key={c} label={CAT_TH[c]} value={totals[c] ?? 0} tone={c === "technology" ? "info" : c === "market" ? "healthy" : "neutral"} />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
