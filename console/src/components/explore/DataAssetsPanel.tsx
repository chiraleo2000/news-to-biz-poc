import React, { useCallback, useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Database, FileSearch, Loader2, RefreshCw, Search, SlidersHorizontal } from "lucide-react";
import { AuthUser, DataAssetQuery, DataAssetsResponse, fetchDataAssets, patchDataAsset } from "../../api";
import {
  EmptyState,
  InputPreview,
  KpiTile,
  MethodBadge,
  Notice,
  OriginBadge,
  OwnerBadge,
  SourceLinkPill,
  SourceUrlLink,
  StagePill,
  cx,
  sourceKindLabel,
  useOwnerOptions,
} from "../FoundryUI";
import { useStudio } from "../StudioContext";
import { BUCKET_LABELS, CHANNEL_TH, METHOD_LABELS, STAGE_TH } from "../../constants";

const PAGE = 60;

const FilterSelect: React.FC<{
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: string[];
  testId: string;
  format?: (v: string) => string;
}> = ({ label, value, onChange, options, testId, format }) => (
  <label className="flex flex-col gap-0.5 text-[11px] font-semibold text-slate-500">
    {label}
    <select data-testid={testId} className="f-select min-w-[120px] font-normal" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">ทั้งหมด</option>
      {options.map((o) => (
        <option key={o} value={o}>
          {format ? format(o) : o}
        </option>
      ))}
    </select>
  </label>
);

const ORIGIN_PILLS: Array<{ id: string; label: string }> = [
  { id: "", label: "ทั้งหมด" },
  { id: "online", label: "ข่าวและเว็บออนไลน์" },
  { id: "on_prem", label: "ไฟล์และคลังภายในองค์กร" },
];

export const DataAssetsPanel: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const { openOwner, openLineage, dataVersion } = useStudio();
  const [filters, setFilters] = useState<DataAssetQuery>({});
  const [text, setText] = useState("");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<DataAssetsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [ownerVersion, setOwnerVersion] = useState(0);
  const [more, setMore] = useState(false);
  const owners = useOwnerOptions(actor, ownerVersion);
  const canEdit = actor.role !== "viewer";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await fetchDataAssets(actor, { ...filters, limit: PAGE, offset }));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดคลังข้อมูลไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  }, [actor, filters, offset]);

  useEffect(() => {
    void load();
  }, [load, dataVersion]);

  const setFilter = (k: keyof DataAssetQuery, v: string) => {
    setOffset(0);
    setFilters((f) => ({ ...f, [k]: v || undefined }));
  };

  const reassign = async (kind: "online" | "on_prem", id: string, ownerId: string | null) => {
    try {
      await patchDataAsset(actor, kind, id, { owner_id: ownerId });
      setNotice("เปลี่ยนเจ้าของข้อมูลแล้ว");
      setOwnerVersion((v) => v + 1);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "เปลี่ยนเจ้าของไม่สำเร็จ");
    }
  };

  const sm = data?.summary;
  const fc = data?.facets;
  const total = data?.total ?? 0;
  const activeExtra = [filters.ingestion_method, filters.channel, filters.type, filters.bucket, filters.owner_id, filters.stage].filter(Boolean).length;

  return (
    <div className="space-y-4" data-testid="data-assets-panel">
      <div className="rounded-md border border-[#B4D6FA] bg-[#F4F9FE] px-4 py-2.5 text-[13px] text-slate-700">
        <b className="text-[#0F6CBD]">เริ่มจากต้นฉบับ:</b> ตารางนี้แสดงข้อมูลที่ <b>เข้ามาจริง</b> (ข่าว ไฟล์ รายการภายใน) พร้อมข้อความตัวอย่างและลิงก์ต้นทาง —
        กด <b>ดูข้อมูลดิบและที่มา</b> เพื่อเปิดต้นฉบับ ดาวน์โหลด และดูผลที่ระบบวิเคราะห์ให้
      </div>

      <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-5">
        <KpiTile label="ข้อมูลทั้งหมด" value={sm?.total_assets ?? 0} testId="assets-kpi-total" />
        <KpiTile label="ข่าวและเว็บออนไลน์" value={sm?.online_assets ?? 0} tone="info" />
        <KpiTile label="ไฟล์และคลังภายใน" value={sm?.on_prem_assets ?? 0} tone="healthy" />
        <KpiTile label="มีลิงก์ต้นฉบับ" value={sm?.with_url ?? 0} hint="คลิกเปิดข่าวจริงได้" />
        <KpiTile label="ไฟล์ที่ดาวน์โหลดได้" value={sm?.uploaded_files ?? 0} />
      </div>

      <div className="f-card-pad space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1" role="group" aria-label="ประเภทข้อมูล">
            {ORIGIN_PILLS.map((p) => {
              const on = (filters.origin ?? "") === p.id;
              return (
                <button
                  key={p.id || "all"}
                  type="button"
                  data-testid={`assets-origin-pill-${p.id || "all"}`}
                  aria-pressed={on}
                  onClick={() => setFilter("origin", p.id)}
                  className={cx(
                    "rounded-full border px-3 py-1 text-[12px] font-medium",
                    on ? "border-[#0F6CBD] bg-[#EBF3FC] text-[#0F6CBD]" : "border-slate-300 bg-white text-slate-600 hover:bg-slate-50"
                  )}
                >
                  {p.label}
                </button>
              );
            })}
          </div>
          <button type="button" className="f-btn f-btn-sm" data-testid="assets-more-filters-toggle" aria-expanded={more} onClick={() => setMore((v) => !v)}>
            <SlidersHorizontal className="h-3 w-3" /> ตัวกรองเพิ่มเติม{activeExtra > 0 ? ` (${activeExtra})` : ""}
          </button>
          <form
            className="relative ml-auto flex min-w-[240px] flex-1 items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              setFilter("q", text.trim());
            }}
          >
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
              <input data-testid="assets-search-input" className="f-input pl-8" placeholder="ค้นหาจากชื่อ เนื้อหาต้นฉบับ หรือลิงก์…" value={text} onChange={(e) => setText(e.target.value)} />
            </div>
            <button type="submit" className="f-btn" data-testid="assets-search-btn">ค้นหา</button>
            <button type="button" className="f-btn" onClick={() => void load()} aria-label="รีเฟรช">
              <RefreshCw className={cx("h-3.5 w-3.5", loading && "animate-spin")} />
            </button>
          </form>
        </div>

        {more && (
          <div className="flex flex-wrap items-end gap-3 border-t border-line pt-3" data-testid="assets-more-filters">
            <FilterSelect label="ประเภทข้อมูล" testId="assets-filter-origin" value={filters.origin ?? ""} onChange={(v) => setFilter("origin", v)} options={fc?.origins.length ? fc.origins : ["online", "on_prem"]} format={(v) => (v === "on_prem" ? "ภายในองค์กร (On-Prem)" : v === "online" ? "ออนไลน์ (Online)" : v)} />
            <FilterSelect label="วิธีนำเข้า" testId="assets-filter-method" value={filters.ingestion_method ?? ""} onChange={(v) => setFilter("ingestion_method", v)} options={fc?.ingestion_methods.length ? fc.ingestion_methods : Object.keys(METHOD_LABELS)} format={(v) => METHOD_LABELS[v] || v} />
            <FilterSelect label="ช่องทาง" testId="assets-filter-channel" value={filters.channel ?? ""} onChange={(v) => setFilter("channel", v)} options={fc?.channels ?? []} format={(v) => CHANNEL_TH[v] || v} />
            <FilterSelect label="ชนิดเอกสาร" testId="assets-filter-type" value={filters.type ?? ""} onChange={(v) => setFilter("type", v)} options={fc?.types ?? []} />
            <FilterSelect label="หมวดเก็บข้อมูล" testId="assets-filter-bucket" value={filters.bucket ?? ""} onChange={(v) => setFilter("bucket", v)} options={fc?.buckets ?? []} format={(v) => BUCKET_LABELS[v] || v} />
            <label className="flex flex-col gap-0.5 text-[11px] font-semibold text-slate-500">
              เจ้าของข้อมูล
              <select data-testid="assets-filter-owner" className="f-select min-w-[130px] font-normal" value={filters.owner_id ?? ""} onChange={(e) => setFilter("owner_id", e.target.value)}>
                <option value="">ทั้งหมด</option>
                {(fc?.owners.length ? fc.owners : owners).map((o) => (
                  <option key={o.owner_id} value={o.owner_id}>{o.name}</option>
                ))}
              </select>
            </label>
            <FilterSelect
              label="ความคืบหน้า"
              testId="assets-filter-stage"
              value={filters.stage ?? ""}
              onChange={(v) => setFilter("stage", v)}
              options={["raw", "tagged", "graph", "signal", "opportunity"]}
              format={(v) => STAGE_TH[v]?.label || v}
            />
            {(activeExtra > 0 || filters.origin) && (
              <button
                type="button"
                className="f-btn f-btn-sm"
                onClick={() => {
                  setOffset(0);
                  setFilters({ q: filters.q });
                }}
              >
                ล้างตัวกรอง
              </button>
            )}
          </div>
        )}
      </div>

      {error && <Notice tone="error">{error}</Notice>}
      {notice && <Notice tone="success" onClose={() => setNotice(null)}>{notice}</Notice>}

      <div className="f-card overflow-hidden">
        <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
          <h3 className="flex items-center gap-2 text-[13px] font-semibold">
            <Database className="h-4 w-4 text-[#0F6CBD]" /> ข้อมูลขาเข้าทั้งหมด (ออนไลน์ + ภายในองค์กร)
          </h3>
          <span className="text-[12px] tabular-nums text-slate-500">
            {total === 0 ? 0 : offset + 1}–{Math.min(offset + PAGE, total)} / {total}
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[860px] text-left" data-testid="data-assets-table">
            <thead>
              <tr>
                <th className="f-th">ข้อมูลต้นฉบับ (Input)</th>
                <th className="f-th">แหล่งที่มา</th>
                <th className="f-th">เจ้าของข้อมูล</th>
                <th className="f-th">สถานะ</th>
                <th className="f-th" />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data?.items.map((a) => (
                <tr
                  key={`${a.asset_kind}-${a.asset_id}`}
                  data-testid={`asset-row-${a.asset_id}`}
                  className="cursor-pointer hover:bg-[#FAFBFD]"
                  onClick={() => openLineage(a.asset_kind, a.asset_id)}
                >
                  <td className="f-td max-w-[420px]">
                    <div className="line-clamp-2 font-medium text-slate-900">{a.title}</div>
                    <InputPreview text={a.input_preview} className="mt-0.5" testId={`asset-preview-${a.asset_id}`} />
                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
                      {a.source_url ? (
                        <SourceLinkPill url={a.source_url} />
                      ) : (
                        <SourceLinkPill fileName={a.filename || a.title} minioKey={a.minio_keys[0]} />
                      )}
                      {a.file_format && <span className="f-pill border-[#E1E4E8] bg-white font-mono text-[10px] text-slate-600">{a.file_format.toUpperCase()}</span>}
                    </div>
                  </td>
                  <td className="f-td">
                    <div className="flex flex-col items-start gap-1">
                      <OriginBadge origin={a.data_origin} />
                      <span className="text-[12px] text-slate-700">{sourceKindLabel(a)}</span>
                      {a.channel && <span className="text-[11px] text-slate-500">{CHANNEL_TH[a.channel] ?? a.channel}</span>}
                    </div>
                  </td>
                  <td className="f-td" onClick={(e) => e.stopPropagation()}>
                    <OwnerBadge owner={a.owner} canEdit={canEdit} owners={owners} onOpen={openOwner} onReassign={(id) => reassign(a.asset_kind, a.asset_id, id)} />
                  </td>
                  <td className="f-td">
                    <StagePill asset={a} />
                  </td>
                  <td className="f-td text-right">
                    <button
                      type="button"
                      data-testid={`asset-lineage-${a.asset_id}`}
                      className="f-btn f-btn-sm whitespace-nowrap"
                      onClick={(e) => {
                        e.stopPropagation();
                        openLineage(a.asset_kind, a.asset_id);
                      }}
                    >
                      <FileSearch className="h-3 w-3" /> ดูข้อมูลดิบและที่มา
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {loading && !data && (
          <div className="flex items-center gap-2 p-6 text-[13px] text-slate-500"><Loader2 className="h-4 w-4 animate-spin" /> กำลังโหลด…</div>
        )}
        {data && data.items.length === 0 && (
          <div className="p-4">
            <EmptyState>ยังไม่มีข้อมูลตามตัวกรองนี้ — ระบบรับข้อมูลเองอัตโนมัติ หรือผู้ดูแลระบบใส่ตัวอย่างได้ที่หน้า “ภาพรวมวงจรข้อมูล”</EmptyState>
          </div>
        )}
        <div className="flex items-center justify-end gap-2 border-t border-line bg-[#FAFBFD] px-4 py-2">
          <button type="button" className="f-btn f-btn-sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
            <ChevronLeft className="h-3 w-3" /> ก่อนหน้า
          </button>
          <button type="button" className="f-btn f-btn-sm" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>
            ถัดไป <ChevronRight className="h-3 w-3" />
          </button>
        </div>
      </div>
    </div>
  );
};
