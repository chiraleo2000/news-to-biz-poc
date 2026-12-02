import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Database, FileText, HardDrive, Network, RefreshCw, XCircle } from "lucide-react";
import { AuthUser, apiFetch } from "../api";

interface Check {
  id: string;
  store: string;
  label: string;
  expected: number;
  actual: number;
  missing: number;
  missing_sample: string[];
  orphans: number | null;
  note: string | null;
  ok: boolean;
  skipped: boolean;
}

interface Reconcile {
  generated_at: string;
  ok: boolean;
  mismatches: number;
  checks: Check[];
  stores: {
    minio: Record<string, number>;
    postgres: Record<string, number>;
    neo4j: { nodes: number; edges: number };
    vault: { notes_db: number; files: number };
  };
}

const num = (n: number | undefined) => (n ?? 0).toLocaleString("th-TH");

const Row: React.FC<{ k: string; v: number | undefined }> = ({ k, v }) => (
  <div className="flex justify-between gap-3 text-xs">
    <span className="text-slate-500">{k}</span>
    <span className="font-mono font-semibold text-slate-900">{num(v)}</span>
  </div>
);

const CheckVerdict: React.FC<{ check: Check }> = ({ check }) => {
  if (check.skipped) return <span className="text-slate-400">ข้าม</span>;
  if (check.ok) return <span className="text-emerald-700">✓ ตรง</span>;
  return (
    <span className="text-rose-700">
      ✗ ขาด {check.missing} (เช่น {check.missing_sample.join(", ")})
    </span>
  );
};

const StoreCard: React.FC<{
  testId: string;
  icon: React.ReactNode;
  title: string;
  subtitle: string;
  ok: boolean;
  children: React.ReactNode;
}> = ({ testId, icon, title, subtitle, ok, children }) => (
  <div className="rounded-xl border border-slate-200 bg-white p-4" data-testid={testId}>
    <div className="mb-2 flex items-start justify-between gap-2">
      <div className="flex items-center gap-2">
        <span className="rounded-lg bg-slate-100 p-1.5 text-slate-700">{icon}</span>
        <div>
          <div className="text-sm font-semibold text-slate-900">{title}</div>
          <div className="text-[11px] text-slate-500">{subtitle}</div>
        </div>
      </div>
      {ok ? <CheckCircle2 className="h-4 w-4 text-emerald-600" /> : <XCircle className="h-4 w-4 text-rose-600" />}
    </div>
    <div className="space-y-1">{children}</div>
  </div>
);

/** The four stores of Part 2 (MinIO, PostgreSQL, Neo4j, Obsidian vault) plus the reconcile verdict. */
export const StoresPanel: React.FC<{ actor: AuthUser; refreshKey?: number }> = ({ actor, refreshKey = 0 }) => {
  const [data, setData] = useState<Reconcile | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await apiFetch<Reconcile>("/v1/pipeline/reconcile?settle_seconds=20", actor));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "ตรวจฐานข้อมูลไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  }, [actor]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const storeOk = (store: string) => (data ? data.checks.filter((c) => c.store === store).every((c) => c.ok) : true);

  return (
    <div className="space-y-3" data-testid="stores-panel">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold text-slate-900">ปลายทาง 4 ฐาน (ส่วนที่ 2)</h3>
          <p className="text-xs text-slate-500">ตรวจว่าข้อมูลที่ฐานข้อมูลบอกว่ามี มีไฟล์/โหนด/โน้ตจริงในที่เก็บอื่นครบ</p>
        </div>
        <div className="flex items-center gap-2">
          {data && (
            <span
              data-testid="reconcile-status"
              className={`rounded-full px-3 py-1 text-xs font-semibold ${data.ok ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"}`}
            >
              {data.ok ? "ตรงกันทั้ง 4 ฐาน (mismatch = 0)" : `พบไม่ตรงกัน ${data.mismatches} รายการ`}
            </span>
          )}
          <button
            type="button"
            data-testid="reconcile-refresh"
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> ตรวจอีกครั้ง
          </button>
        </div>
      </div>
      {error && <div className="rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}
      {data && (
        <>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            <StoreCard
              testId="store-minio"
              icon={<HardDrive className="h-4 w-4" />}
              title="MinIO (S3)"
              subtitle="ไฟล์ต้นฉบับ / อ่านแล้ว / โครงสร้าง"
              ok={storeOk("minio")}
            >
              <Row k="raw/ ต้นฉบับ" v={data.stores.minio.raw} />
              <Row k="parsed/ ข้อความที่อ่านแล้ว" v={data.stores.minio.parsed} />
              <Row k="structured/ กราฟและผลวิเคราะห์" v={data.stores.minio.structured} />
              <Row k="internal/ ฐานภายใน" v={data.stores.minio.internal} />
            </StoreCard>
            <StoreCard
              testId="store-postgres"
              icon={<Database className="h-4 w-4" />}
              title="PostgreSQL + pgvector"
              subtitle="ทะเบียน หลักฐาน chunk เวกเตอร์"
              ok={storeOk("postgres")}
            >
              <Row k="payloads" v={data.stores.postgres.payloads} />
              <Row k="raw_records" v={data.stores.postgres.raw_records} />
              <Row k="chunks (พร้อมเวกเตอร์)" v={data.stores.postgres.chunks} />
              <Row k="evidence" v={data.stores.postgres.evidence} />
              <Row k="signals / analysis_results" v={(data.stores.postgres.signals ?? 0) + (data.stores.postgres.analysis_results ?? 0)} />
            </StoreCard>
            <StoreCard
              testId="store-neo4j"
              icon={<Network className="h-4 w-4" />}
              title="Neo4j"
              subtitle="กราฟความรู้ (canonical_id)"
              ok={storeOk("neo4j")}
            >
              <Row k="โหนด" v={data.stores.neo4j.nodes} />
              <Row k="เส้นความสัมพันธ์" v={data.stores.neo4j.edges} />
              <Row k="graph_outbox ที่ฉายแล้ว" v={data.stores.postgres.graph_outbox} />
            </StoreCard>
            <StoreCard
              testId="store-vault"
              icon={<FileText className="h-4 w-4" />}
              title="Obsidian vault"
              subtitle="โน้ต .md พร้อม wikilink"
              ok={storeOk("vault")}
            >
              <Row k="โน้ตใน PostgreSQL" v={data.stores.vault.notes_db} />
              <Row k="ไฟล์ .md จริง" v={data.stores.vault.files} />
            </StoreCard>
          </div>
          <details className="rounded-xl border border-slate-200 bg-white p-3 text-xs" data-testid="reconcile-checks">
            <summary className="cursor-pointer font-medium text-slate-700">รายละเอียดการตรวจ {data.checks.length} ข้อ</summary>
            <table className="mt-2 w-full text-left">
              <thead className="text-slate-500">
                <tr>
                  <th className="py-1 pr-3">ฐาน</th>
                  <th className="py-1 pr-3">สิ่งที่ตรวจ</th>
                  <th className="py-1 pr-3 text-right">ควรมี</th>
                  <th className="py-1 pr-3 text-right">พบจริง</th>
                  <th className="py-1">ผล</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.checks.map((c) => (
                  <tr key={c.id} data-testid={`reconcile-check-${c.id}`}>
                    <td className="py-1.5 pr-3 font-mono text-slate-600">{c.store}</td>
                    <td className="py-1.5 pr-3 text-slate-800">
                      {c.label}
                      {c.note && <span className="ml-1 text-slate-400">({c.note})</span>}
                    </td>
                    <td className="py-1.5 pr-3 text-right font-mono">{num(c.expected)}</td>
                    <td className="py-1.5 pr-3 text-right font-mono">{num(c.actual)}</td>
                    <td className="py-1.5">
                      <CheckVerdict check={c} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </>
      )}
    </div>
  );
};
