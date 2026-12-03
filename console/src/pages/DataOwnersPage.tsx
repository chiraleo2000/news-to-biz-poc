import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  ClipboardList,
  Loader2,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  UserCog,
  UserPlus,
  Users,
} from "lucide-react";
import {
  AssignTargetType,
  AuthUser,
  ConnectionRow,
  DataAssetRow,
  DataOwnerInput,
  DataOwnerWithStats,
  DataOwnersResponse,
  OwnerScope,
  SourceRow,
  apiFetch,
  assignToOwner,
  createDataOwner,
  deactivateDataOwner,
  fetchConnections,
  fetchDataAssets,
  fetchDataOwners,
  fetchSources,
  reprocessOwner,
  shortTime,
  syncOwner,
  updateDataOwner,
} from "../api";
import { BUCKET_LABELS, INTERNAL_DB_LABELS } from "../constants";
import {
  AutoPill,
  EmptyState,
  InputPreview,
  InspectLineageButton,
  KpiTile,
  Modal,
  Notice,
  OriginBadge,
  OverflowMenu,
  PageHeader,
  SlideOverDrawer,
  SourceLinkPill,
  SourceUrlLink,
  StatusPill,
  Tone,
  cx,
  initialsOf,
  toneForStatus,
} from "../components/FoundryUI";
import { useStudio } from "../components/StudioContext";

const SCOPES: Array<{ id: "all" | OwnerScope; label: string }> = [
  { id: "all", label: "ทั้งหมด" },
  { id: "hybrid", label: "Hybrid" },
  { id: "online", label: "Online" },
  { id: "on_prem", label: "On-Premises" },
];

const STATUS_TH: Record<string, string> = { active: "ใช้งานอยู่", inactive: "ปิดใช้งาน", disabled: "ปิดใช้งาน", paused: "พักไว้" };
const HEALTH_TH: Record<string, string> = {
  healthy: "สุขภาพดี",
  good: "สุขภาพดี",
  ok: "สุขภาพดี",
  active: "สุขภาพดี",
  warning: "ควรตรวจ",
  degraded: "ควรตรวจ",
  attention: "ควรตรวจ",
  stale: "ข้อมูลเก่า",
  critical: "ต้องแก้ไข",
  error: "ต้องแก้ไข",
  unhealthy: "ต้องแก้ไข",
  down: "ต้องแก้ไข",
};

const countOf = (v: unknown): number => (Array.isArray(v) ? v.length : typeof v === "number" ? v : 0);

function healthTone(h: string): Tone {
  const v = h.toLowerCase();
  if (["healthy", "good", "ok", "active"].includes(v)) return "healthy";
  if (["warning", "degraded", "attention", "stale"].includes(v)) return "warning";
  if (["critical", "error", "unhealthy", "down"].includes(v)) return "error";
  return "neutral";
}

const EMPTY_FORM: DataOwnerInput = {
  name: "",
  email: "",
  department: "",
  role_title: "",
  scope: "hybrid",
  owned_buckets: [],
  owned_internal_dbs: [],
  sla_hours: 24,
  status: "active",
  notes: "",
};

/* ------------------------------------------------------------------ create / edit modal */

const OwnerFormModal: React.FC<{
  actor: AuthUser;
  owner: DataOwnerWithStats | null; // null = create
  open: boolean;
  onClose: () => void;
  onSaved: (msg: string) => void;
}> = ({ actor, owner, open, onClose, onSaved }) => {
  const [form, setForm] = useState<DataOwnerInput>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null);
    setForm(
      owner
        ? {
            name: owner.name,
            email: owner.email,
            department: owner.department,
            role_title: owner.role_title,
            scope: owner.scope,
            owned_buckets: owner.owned_buckets,
            owned_internal_dbs: owner.owned_internal_dbs,
            sla_hours: owner.sla_hours,
            status: owner.status,
            notes: owner.notes,
          }
        : EMPTY_FORM
    );
  }, [open, owner]);

  const set = <K extends keyof DataOwnerInput>(k: K, v: DataOwnerInput[K]) => setForm((f) => ({ ...f, [k]: v }));
  const toggle = (k: "owned_buckets" | "owned_internal_dbs", v: string) =>
    setForm((f) => {
      const cur = f[k] ?? [];
      return { ...f, [k]: cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v] };
    });

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.name?.trim()) {
      setError("กรุณากรอกชื่อเจ้าของข้อมูล");
      return;
    }
    const email = (form.email ?? "").trim();
    if (!email || !/^[^@\s]+@[^@\s]+$/.test(email)) {
      setError("กรุณากรอกอีเมลให้ถูกต้อง");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      if (owner) {
        await updateDataOwner(actor, owner.owner_id, { ...form, email });
        onSaved(`บันทึกการแก้ไข “${form.name}” แล้ว`);
      } else {
        await createDataOwner(actor, { ...form, email, owner_id: `OWN-${Date.now().toString(36).toUpperCase()}` });
        onSaved(`เพิ่มเจ้าของข้อมูล “${form.name}” แล้ว`);
      }
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "บันทึกไม่สำเร็จ");
    } finally {
      setSaving(false);
    }
  };

  const deactivate = async () => {
    if (!owner) return;
    setSaving(true);
    try {
      await deactivateDataOwner(actor, owner.owner_id);
      onSaved(`ปิดการใช้งาน “${owner.name}” แล้ว`);
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "ปิดการใช้งานไม่สำเร็จ");
    } finally {
      setSaving(false);
    }
  };

  const label = "mb-1 block text-[11px] font-semibold text-slate-600";
  return (
    <Modal
      open={open}
      onClose={onClose}
      testId="owner-form-modal"
      title={owner ? `แก้ไขเจ้าของข้อมูล · ${owner.name}` : "เพิ่มเจ้าของข้อมูล"}
      width="max-w-2xl"
      footer={
        <>
          {owner && actor.role === "admin" && owner.status === "active" && (
            <button type="button" className="f-btn mr-auto text-[#C50F1F]" disabled={saving} onClick={() => void deactivate()} data-testid="owner-deactivate-btn">
              ปิดการใช้งาน
            </button>
          )}
          <button type="button" className="f-btn" onClick={onClose}>
            ยกเลิก
          </button>
          <button type="submit" form="owner-form" className="f-btn-primary" disabled={saving} data-testid="owner-save-btn">
            {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />} บันทึก
          </button>
        </>
      }
    >
      <form id="owner-form" onSubmit={(e) => void save(e)} className="space-y-3">
        {error && <Notice tone="error">{error}</Notice>}
        <div className="grid gap-3 md:grid-cols-2">
          <div>
            <label className={label} htmlFor="owner-name">ชื่อ</label>
            <input id="owner-name" data-testid="owner-name-input" className="f-input" value={form.name ?? ""} onChange={(e) => set("name", e.target.value)} />
          </div>
          <div>
            <label className={label} htmlFor="owner-email">อีเมล</label>
            <input id="owner-email" data-testid="owner-email-input" type="email" className="f-input" value={form.email ?? ""} onChange={(e) => set("email", e.target.value)} />
          </div>
          <div>
            <label className={label} htmlFor="owner-dept">หน่วยงาน / แผนก</label>
            <input id="owner-dept" className="f-input" value={form.department ?? ""} onChange={(e) => set("department", e.target.value)} />
          </div>
          <div>
            <label className={label} htmlFor="owner-role">ตำแหน่ง</label>
            <input id="owner-role" className="f-input" value={form.role_title ?? ""} onChange={(e) => set("role_title", e.target.value)} />
          </div>
          <div>
            <label className={label} htmlFor="owner-scope">ขอบเขต (Scope)</label>
            <select id="owner-scope" className="f-select w-full" value={form.scope} onChange={(e) => set("scope", e.target.value as OwnerScope)}>
              <option value="hybrid">Hybrid / Fused</option>
              <option value="online">Online</option>
              <option value="on_prem">On-Premises</option>
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className={label} htmlFor="owner-sla">SLA (ชั่วโมง)</label>
              <input id="owner-sla" type="number" min={1} className="f-input" value={form.sla_hours ?? 24} onChange={(e) => set("sla_hours", Number(e.target.value) || 24)} />
            </div>
            <div>
              <label className={label} htmlFor="owner-status">สถานะ</label>
              <select id="owner-status" className="f-select w-full" value={form.status} onChange={(e) => set("status", e.target.value)}>
                <option value="active">active</option>
                <option value="inactive">inactive</option>
              </select>
            </div>
          </div>
        </div>
        <div>
          <div className={label}>Buckets ที่ดูแล (Online)</div>
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(BUCKET_LABELS).map(([k, v]) => {
              const on = (form.owned_buckets ?? []).includes(k);
              return (
                <button
                  key={k}
                  type="button"
                  onClick={() => toggle("owned_buckets", k)}
                  className={cx("f-pill cursor-pointer", on ? "border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]" : "border-slate-200 bg-white text-slate-500 hover:bg-slate-50")}
                >
                  {v}
                </button>
              );
            })}
          </div>
        </div>
        <div>
          <div className={label}>คลัง On-Premises ที่ดูแล</div>
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(INTERNAL_DB_LABELS).map(([k, v]) => {
              const on = (form.owned_internal_dbs ?? []).includes(k);
              return (
                <button
                  key={k}
                  type="button"
                  onClick={() => toggle("owned_internal_dbs", k)}
                  className={cx("f-pill cursor-pointer", on ? "border-[#A7D7B9] bg-[#E6F4EA] text-[#107C41]" : "border-slate-200 bg-white text-slate-500 hover:bg-slate-50")}
                >
                  {v}
                </button>
              );
            })}
          </div>
        </div>
        <div>
          <label className={label} htmlFor="owner-notes">หมายเหตุ</label>
          <textarea id="owner-notes" rows={2} className="f-input" value={form.notes ?? ""} onChange={(e) => set("notes", e.target.value)} />
        </div>
      </form>
    </Modal>
  );
};

/* ------------------------------------------------------------------ assign modal */

type AssignKind = "source" | "connection" | "bucket";

const AssignModal: React.FC<{
  actor: AuthUser;
  owner: DataOwnerWithStats | null;
  onClose: () => void;
  onDone: (msg: string) => void;
}> = ({ actor, owner, onClose, onDone }) => {
  const [kind, setKind] = useState<AssignKind>("source");
  const [sources, setSources] = useState<SourceRow[]>([]);
  const [conns, setConns] = useState<ConnectionRow[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!owner) return;
    setKind("source");
    setSelected([]);
    setError(null);
    void fetchSources(actor).then(setSources).catch(() => setSources([]));
    void fetchConnections(actor).then(setConns).catch(() => setConns([]));
  }, [owner, actor]);

  useEffect(() => setSelected([]), [kind]);

  if (!owner) return null;

  const options: Array<{ id: string; label: string; sub: string; mine: boolean }> =
    kind === "source"
      ? sources.map((s) => ({ id: s.source_id, label: s.name || s.source_id, sub: `${s.source_id} · ${s.owner_name || "ยังไม่มีเจ้าของ"}`, mine: s.owner_id === owner.owner_id }))
      : kind === "connection"
        ? conns.map((c) => ({ id: c.conn_id, label: c.name || c.conn_id, sub: `${c.conn_id} · ${c.owner_name || "ยังไม่มีเจ้าของ"}`, mine: c.owner_id === owner.owner_id }))
        : Object.entries(BUCKET_LABELS).map(([k, v]) => ({ id: k, label: v, sub: k, mine: owner.owned_buckets.includes(k) }));

  const submit = async () => {
    if (selected.length === 0) return;
    setSaving(true);
    setError(null);
    try {
      await assignToOwner(actor, owner.owner_id, kind as AssignTargetType, selected);
      onDone(`มอบหมาย ${selected.length} รายการให้ ${owner.name} แล้ว`);
      onClose();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "มอบหมายไม่สำเร็จ");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      testId="owner-assign-modal"
      title={`มอบหมายแหล่ง/คลัง · ${owner.name}`}
      footer={
        <>
          <button type="button" className="f-btn" onClick={onClose}>ยกเลิก</button>
          <button type="button" className="f-btn-primary" disabled={saving || selected.length === 0} onClick={() => void submit()} data-testid="owner-assign-submit">
            {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />} มอบหมาย ({selected.length})
          </button>
        </>
      }
    >
      <div className="space-y-3">
        {error && <Notice tone="error">{error}</Notice>}
        <div className="flex gap-1 border-b border-line">
          {([
            ["source", "แหล่งข้อมูล (source_configs)"],
            ["connection", "การเชื่อมต่อ (connections)"],
            ["bucket", "Buckets"],
          ] as Array<[AssignKind, string]>).map(([k, l]) => (
            <button key={k} type="button" className={cx("f-tab", kind === k && "f-tab-active")} onClick={() => setKind(k)}>
              {l}
            </button>
          ))}
        </div>
        <div className="max-h-72 space-y-1 overflow-y-auto">
          {options.length === 0 && <EmptyState>ไม่พบรายการ</EmptyState>}
          {options.map((o) => (
            <label key={o.id} className="flex cursor-pointer items-center gap-2 rounded-md border border-line px-3 py-2 hover:bg-[#FAFBFD]">
              <input
                type="checkbox"
                checked={selected.includes(o.id)}
                onChange={() => setSelected((s) => (s.includes(o.id) ? s.filter((x) => x !== o.id) : [...s, o.id]))}
              />
              <div className="min-w-0 flex-1">
                <div className="truncate text-[13px] font-medium">{o.label}</div>
                <div className="truncate text-[11px] text-slate-500">{o.sub}</div>
              </div>
              {o.mine && <StatusPill tone="healthy">ของ {owner.name.split(" ")[0]}</StatusPill>}
            </label>
          ))}
        </div>
      </div>
    </Modal>
  );
};

/* ------------------------------------------------------------------ workbench drawer */

interface QuarantineRow {
  quarantine_id: string;
  raw_id: string;
  reason: string;
  failed_rule: string | null;
  status: string;
  owner_id?: string | null;
}

const OwnerWorkbench: React.FC<{
  actor: AuthUser;
  owner: DataOwnerWithStats;
  onClose: () => void;
  onNotice: (msg: string, tone?: "success" | "error") => void;
  onChanged: () => void;
}> = ({ actor, owner, onClose, onNotice, onChanged }) => {
  const [sources, setSources] = useState<SourceRow[]>([]);
  const [assets, setAssets] = useState<DataAssetRow[]>([]);
  const [quarantine, setQuarantine] = useState<QuarantineRow[]>([]);
  const [running, setRunning] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const canEdit = actor.role !== "viewer";

  const load = useCallback(async () => {
    setLoading(true);
    const [src, ast, qr] = await Promise.all([
      fetchSources(actor).catch(() => [] as SourceRow[]),
      fetchDataAssets(actor, { owner_id: owner.owner_id, limit: 100 }).catch(() => null),
      apiFetch<QuarantineRow[]>("/v1/pipeline/quarantine", actor).catch(() => [] as QuarantineRow[]),
    ]);
    setSources(src);
    const items = ast?.items ?? [];
    setAssets(items);
    const ownedRaw = new Set(items.map((a) => a.asset_id));
    setQuarantine(qr.filter((q) => q.status === "open" && (q.owner_id === owner.owner_id || ownedRaw.has(q.raw_id))));
    setLoading(false);
  }, [actor, owner.owner_id]);

  useEffect(() => {
    void load();
  }, [load]);

  const urlFor = (id: string): string | null => {
    const s = sources.find((x) => x.source_id === id);
    const cfg = (s?.config_json ?? {}) as Record<string, unknown>;
    const cand = [s?.url, s?.endpoint, cfg.url, cfg.feed_url].find((v) => typeof v === "string" && v.startsWith("http"));
    return (cand as string | undefined) ?? null;
  };

  const runSource = async (sourceId: string) => {
    setRunning(sourceId);
    try {
      const res = await syncOwner(actor, owner.owner_id, [sourceId]);
      onNotice(`สั่งดึง ${sourceId} แล้ว · queued jobs ${countOf(res.queued_jobs)}`);
      onChanged();
    } catch (e: unknown) {
      onNotice(e instanceof Error ? e.message : "สั่งดึงไม่สำเร็จ", "error");
    } finally {
      setRunning(null);
    }
  };

  const resolve = async (qid: string) => {
    try {
      await apiFetch(`/v1/pipeline/quarantine/${qid}/resolve`, actor, { method: "POST" });
      onNotice(`Resolve ${qid} แล้ว`);
      await load();
      onChanged();
    } catch (e: unknown) {
      onNotice(e instanceof Error ? e.message : "Resolve ไม่สำเร็จ", "error");
    }
  };

  const online = assets.filter((a) => a.asset_kind === "online").slice(0, 10);
  const onPrem = assets.filter((a) => a.asset_kind === "on_prem").slice(0, 10);
  const assigned = owner.assigned_sources;

  return (
    <SlideOverDrawer
      open
      onClose={onClose}
      testId="owner-workbench-drawer"
      zIndex={50}
      width="max-w-[760px]"
      title={
        <span className="flex items-center gap-2">
          <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[#0F6CBD] text-[11px] font-bold text-white">{initialsOf(owner.name)}</span>
          {owner.name} · โต๊ะงานเจ้าของข้อมูล
        </span>
      }
      subtitle={`${owner.department || "—"} · ${owner.role_title || "—"} · SLA ${owner.sla_hours} ชม.`}
      headerActions={
        <button type="button" className="f-btn f-btn-sm" onClick={() => void load()}>
          <RefreshCw className={cx("h-3.5 w-3.5", loading && "animate-spin")} />
        </button>
      }
    >
      <div className="space-y-4">
        <section className="f-card overflow-hidden">
          <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
            <h4 className="text-[13px] font-semibold">แหล่งข้อมูลที่ดูแล ({assigned.length})</h4>
            <div className="flex items-center gap-2">
              <AutoPill>ดึงอัตโนมัติตามรอบ</AutoPill>
              <OverflowMenu
                testId="workbench-menu"
                items={[
                  {
                    label: "ดึงข้อมูลทุกแหล่งตอนนี้",
                    hint: "Manual · ใช้เมื่อจำเป็นเท่านั้น",
                    testId: "workbench-sync-all",
                    disabled: !canEdit || assigned.length === 0,
                    onClick: () =>
                      void syncOwner(actor, owner.owner_id)
                        .then((r) => {
                          onNotice(`สั่งดึงทั้งหมดแล้ว · queued jobs ${countOf(r.queued_jobs)}`);
                          onChanged();
                        })
                        .catch((e: unknown) => onNotice(e instanceof Error ? e.message : "ล้มเหลว", "error")),
                  },
                ]}
              />
            </div>
          </div>
          {assigned.length === 0 ? (
            <div className="p-4"><EmptyState>ยังไม่ได้มอบหมายแหล่งข้อมูล — กด “มอบหมายแหล่ง/คลัง” บนการ์ด</EmptyState></div>
          ) : (
            <table className="w-full text-left">
              <thead>
                <tr><th className="f-th">แหล่งข้อมูลและลิงก์ต้นทาง</th><th className="f-th">ประเภท</th><th className="f-th">ดึงล่าสุด</th><th className="f-th" /></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {assigned.map((s) => {
                  const url = s.url || urlFor(s.source_id);
                  return (
                    <tr key={s.source_id}>
                      <td className="f-td">
                        <div className="font-medium">{s.name}</div>
                        <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                          <StatusPill tone={toneForStatus(s.status)}>{STATUS_TH[s.status] ?? s.status}</StatusPill>
                        </div>
                        <div className="pt-1">{url ? <SourceUrlLink url={url} kind="original" /> : <SourceLinkPill url={url} />}</div>
                      </td>
                      <td className="f-td"><OriginBadge origin={s.data_origin} compact /></td>
                      <td className="f-td text-[12px] text-slate-600">
                        <div>{shortTime(s.last_run_at)}</div>
                        <div className="text-[10px] text-slate-400">ดึงอัตโนมัติ</div>
                      </td>
                      <td className="f-td text-right">
                        {running === s.source_id ? (
                          <Loader2 className="ml-auto h-3.5 w-3.5 animate-spin text-slate-400" />
                        ) : (
                          <OverflowMenu
                            testId={`workbench-source-menu-${s.source_id}`}
                            items={[{ label: "ดึงแหล่งนี้ตอนนี้", hint: "Manual · ใช้เมื่อจำเป็นเท่านั้น", disabled: !canEdit, onClick: () => void runSource(s.source_id) }]}
                          />
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </section>

        <div className="grid gap-4 md:grid-cols-2">
          {([
            ["ข้อมูลดิบล่าสุดจากแหล่งออนไลน์ (Input)", online, "online"],
            ["ข้อมูลดิบล่าสุดจากคลังภายใน (Input)", onPrem, "on_prem"],
          ] as Array<[string, DataAssetRow[], "online" | "on_prem"]>).map(([title, list, kind]) => (
            <section key={kind} className="f-card-pad" data-testid={`workbench-inputs-${kind}`}>
              <div className="mb-2 flex items-center justify-between">
                <h4 className="f-section-title">{title}</h4>
                <OriginBadge origin={kind} compact />
              </div>
              <div className="space-y-1.5">
                {list.length === 0 && <div className="text-[12px] text-slate-400">ไม่มีรายการ</div>}
                {list.map((a) => (
                  <div key={a.asset_id} className="rounded-md border border-line px-2.5 py-1.5">
                    <div className="line-clamp-2 text-[12px] font-medium text-slate-900">{a.title}</div>
                    <InputPreview text={a.input_preview} className="mt-0.5" />
                    <div className="mt-1 flex flex-wrap items-center gap-1.5">
                      <SourceLinkPill url={a.source_url} fileName={a.filename || a.title} minioKey={a.minio_keys[0]} />
                      <InspectLineageButton kind={a.asset_kind} id={a.asset_id} />
                    </div>
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>

        <section className="f-card-pad">
          <h4 className="f-section-title mb-2 flex items-center gap-1.5"><ShieldAlert className="h-3.5 w-3.5 text-[#8A5100]" /> ข้อมูลที่ถูกกักไว้ตรวจ ({quarantine.length})</h4>
          <div className="space-y-1.5">
            {quarantine.length === 0 && <div className="text-[12px] text-slate-400">ไม่มี Quarantine ที่เปิดอยู่สำหรับเจ้าของนี้</div>}
            {quarantine.map((q) => (
              <div key={q.quarantine_id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#F5DE9A] bg-[#FFF4CE]/50 px-3 py-2">
                <div className="min-w-0 text-[12px]">
                  <div className="font-mono font-semibold">{q.quarantine_id} · {q.raw_id}</div>
                  <div className="text-slate-700">{q.reason}</div>
                </div>
                <button type="button" className="f-btn-primary f-btn-sm" disabled={!canEdit} onClick={() => void resolve(q.quarantine_id)}>
                  <CheckCircle2 className="h-3 w-3" /> ยืนยันว่าตรวจแล้ว
                </button>
              </div>
            ))}
          </div>
        </section>
      </div>
    </SlideOverDrawer>
  );
};

/* ------------------------------------------------------------------ page */

export const DataOwnersPage: React.FC<{
  actor: AuthUser;
  focusOwnerId?: string | null;
  onFocusConsumed?: () => void;
}> = ({ actor, focusOwnerId, onFocusConsumed }) => {
  const { dataVersion } = useStudio();
  const [scope, setScope] = useState<"all" | OwnerScope>("all");
  const [query, setQuery] = useState("");
  const [data, setData] = useState<DataOwnersResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ msg: string; tone: "success" | "error" } | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<DataOwnerWithStats | null>(null);
  const [assigning, setAssigning] = useState<DataOwnerWithStats | null>(null);
  const [bench, setBench] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const canEdit = actor.role !== "viewer";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await fetchDataOwners(actor, { scope: scope === "all" ? undefined : scope }));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดเจ้าของข้อมูลไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  }, [actor, scope]);

  useEffect(() => {
    void load();
  }, [load, dataVersion]);

  useEffect(() => {
    if (focusOwnerId && data) {
      setBench(focusOwnerId);
      onFocusConsumed?.();
    }
  }, [focusOwnerId, data, onFocusConsumed]);

  const flash = (msg: string, tone: "success" | "error" = "success") => setNotice({ msg, tone });

  const owners = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (data?.items ?? []).filter((o) => {
      if (scope !== "all" && o.scope !== scope) return false;
      if (!q) return true;
      return [o.name, o.email, o.department, o.role_title, o.owner_id, ...o.owned_buckets].some((v) => v.toLowerCase().includes(q));
    });
  }, [data, query, scope]);

  const sync = async (o: DataOwnerWithStats) => {
    setBusy(`sync-${o.owner_id}`);
    try {
      const r = await syncOwner(actor, o.owner_id);
      flash(`สั่งดึงข้อมูลของ ${o.name} แล้ว · triggered sources ${countOf(r.triggered_sources)} · queued jobs ${countOf(r.queued_jobs)}`);
      await load();
    } catch (e: unknown) {
      flash(e instanceof Error ? e.message : "สั่งดึงข้อมูลไม่สำเร็จ", "error");
    } finally {
      setBusy(null);
    }
  };

  const reprocess = async (o: DataOwnerWithStats) => {
    setBusy(`re-${o.owner_id}`);
    try {
      const r = await reprocessOwner(actor, o.owner_id);
      flash(`ส่งประมวลผลใหม่ (Step 3–7) ของ ${o.name} แล้ว · requeued ${r.requeued ?? 0} รายการ`);
      await load();
    } catch (e: unknown) {
      flash(e instanceof Error ? e.message : "ประมวลผลใหม่ไม่สำเร็จ", "error");
    } finally {
      setBusy(null);
    }
  };

  const benchOwner = data?.items.find((o) => o.owner_id === bench) ?? null;
  const sm = data?.summary;
  const assignedActive = (data?.items ?? []).reduce((a, o) => a + o.stats.active_sources_count, 0);

  return (
    <div className="space-y-4" data-testid="owners-page">
      <PageHeader
        icon={<UserCog className="h-5 w-5" />}
        title="เจ้าของและคุณภาพข้อมูล"
        subtitle="ทุกแหล่งข้อมูลมีผู้รับผิดชอบ · ระบบดึงและประมวลผลให้เองอัตโนมัติ · เจ้าของแค่ตรวจที่มาและคุณภาพ"
        actions={
          <>
            <AutoPill>ดึงข้อมูลอัตโนมัติ</AutoPill>
            <button type="button" className="f-btn" onClick={() => void load()} aria-label="รีเฟรช">
              <RefreshCw className={cx("h-3.5 w-3.5", loading && "animate-spin")} /> รีเฟรช
            </button>
            <button
              type="button"
              className="f-btn-primary"
              disabled={!canEdit}
              data-testid="owner-add-btn"
              onClick={() => {
                setEditing(null);
                setFormOpen(true);
              }}
            >
              <Plus className="h-3.5 w-3.5" /> เพิ่มเจ้าของข้อมูล
            </button>
          </>
        }
      />

      {error && <Notice tone="error">{error}</Notice>}
      {notice && (
        <Notice tone={notice.tone} testId="owners-notice" onClose={() => setNotice(null)}>
          {notice.msg}
        </Notice>
      )}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5" data-testid="owners-kpis">
        <KpiTile label="เจ้าของข้อมูลทั้งหมด" value={sm?.total_owners ?? 0} hint={`ใช้งานอยู่ ${sm?.active_owners ?? 0} คน`} icon={<Users className="h-4 w-4" />} testId="owners-kpi-total" />
        <KpiTile label="แหล่งที่มีเจ้าของแล้ว" value={assignedActive} tone="healthy" hint="เปิดใช้และมีผู้รับผิดชอบ" testId="owners-kpi-assigned" />
        <KpiTile
          label="ยังไม่มีเจ้าของ (แหล่ง / ข้อมูล)"
          value={`${sm?.unassigned_sources ?? 0} / ${sm?.unassigned_assets ?? 0}`}
          tone={(sm?.unassigned_sources ?? 0) + (sm?.unassigned_assets ?? 0) > 0 ? "warning" : "healthy"}
          hint="ยังไม่มีผู้รับผิดชอบ"
          testId="owners-kpi-unassigned"
        />
        <KpiTile label="ข้อมูลที่ถูกกักตรวจ" value={sm?.open_quarantine ?? 0} tone={(sm?.open_quarantine ?? 0) > 0 ? "error" : "healthy"} hint="รอเจ้าของตรวจ" testId="owners-kpi-quarantine" />
        <KpiTile label="คำขอรออนุมัติ" value={sm?.pending_requests ?? 0} tone={(sm?.pending_requests ?? 0) > 0 ? "warning" : "neutral"} hint="คำขอเพิ่มแหล่งข้อมูล" testId="owners-kpi-requests" />
      </div>

      <div className="f-card flex flex-wrap items-center gap-3 px-3 py-2">
        <div className="flex items-center gap-1" role="tablist" aria-label="Scope filter">
          {SCOPES.map((s) => (
            <button
              key={s.id}
              type="button"
              data-testid={`owner-scope-${s.id}`}
              onClick={() => setScope(s.id)}
              className={cx(
                "rounded-md px-2.5 py-1 text-[12px] font-medium",
                scope === s.id ? "bg-[#EBF3FC] text-[#0F6CBD]" : "text-slate-600 hover:bg-slate-100"
              )}
            >
              {s.label}
            </button>
          ))}
        </div>
        <div className="relative ml-auto w-full max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
          <input
            data-testid="owner-search-input"
            className="f-input pl-8"
            placeholder="ค้นหาชื่อ อีเมล แผนก bucket…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </div>

      {loading && !data && (
        <div className="flex items-center gap-2 py-8 text-[13px] text-slate-500"><Loader2 className="h-4 w-4 animate-spin" /> กำลังโหลด…</div>
      )}
      {data && owners.length === 0 && (
        <EmptyState>
          ไม่พบเจ้าของข้อมูลตามตัวกรอง — กด <b>เพิ่มเจ้าของข้อมูล</b> เพื่อเริ่มกำหนดผู้รับผิดชอบ
        </EmptyState>
      )}

      <div className="grid gap-4 xl:grid-cols-2" data-testid="owners-list">
        {owners.map((o) => (
          <article key={o.owner_id} data-testid={`owner-card-${o.owner_id}`} className={cx("f-card flex flex-col", o.status !== "active" && "opacity-70")}>
            <div className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
              <div className="flex min-w-0 items-start gap-3">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#0F6CBD] text-[13px] font-bold text-white">{initialsOf(o.name)}</span>
                <div className="min-w-0">
                  <div className="truncate text-[15px] font-semibold text-slate-900">{o.name}</div>
                  <div className="truncate text-[12px] text-slate-500">{o.email || "—"}</div>
                  <div className="truncate text-[12px] text-slate-600">{[o.department, o.role_title].filter(Boolean).join(" · ") || "—"}</div>
                </div>
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1">
                <OriginBadge origin={o.scope} />
                <div className="flex items-center gap-1">
                  <StatusPill tone={toneForStatus(o.status)}>{STATUS_TH[o.status] ?? o.status}</StatusPill>
                  <StatusPill tone={healthTone(o.stats.health)}>{HEALTH_TH[o.stats.health.toLowerCase()] ?? o.stats.health}</StatusPill>
                </div>
              </div>
            </div>

            <div className="space-y-2 px-4 py-3">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="w-20 shrink-0 text-[11px] text-slate-500">หมวดออนไลน์</span>
                {o.owned_buckets.length === 0 && <span className="text-[11px] text-slate-400">—</span>}
                {o.owned_buckets.map((b) => (
                  <span key={b} className="f-pill border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]">{BUCKET_LABELS[b] || b}</span>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="w-20 shrink-0 text-[11px] text-slate-500">คลังภายใน</span>
                {o.owned_internal_dbs.length === 0 && <span className="text-[11px] text-slate-400">—</span>}
                {o.owned_internal_dbs.map((b) => (
                  <span key={b} className="f-pill border-[#A7D7B9] bg-[#E6F4EA] text-[#107C41]">{INTERNAL_DB_LABELS[b] || b}</span>
                ))}
              </div>
              <dl className="grid grid-cols-3 gap-2 pt-1 sm:grid-cols-6">
                {([
                  ["แหล่งที่เปิด", `${o.stats.active_sources_count}/${o.stats.sources_count}`],
                  ["ออนไลน์", o.stats.online_records_count],
                  ["ภายใน", o.stats.on_prem_records_count],
                  ["สัญญาณ", o.stats.signals_count],
                  ["กักตรวจ", o.stats.open_quarantine_count],
                  ["รออนุมัติ", o.stats.pending_requests_count],
                ] as Array<[string, string | number]>).map(([k, v]) => (
                  <div key={k} className="rounded-md bg-[#F5F6F8] px-2 py-1.5 text-center">
                    <dt className="text-[10px] tracking-wide text-slate-500">{k}</dt>
                    <dd className={cx("text-[15px] font-semibold tabular-nums", k === "กักตรวจ" && Number(v) > 0 ? "text-[#C50F1F]" : "text-slate-900")}>{v}</dd>
                  </div>
                ))}
              </dl>
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500" data-testid={`owner-fresh-${o.owner_id}`}>
                <AutoPill>อัตโนมัติ</AutoPill>
                ข้อมูลเข้าล่าสุด {shortTime(o.stats.last_ingested_at)} · ควรอัปเดตทุก {o.sla_hours} ชม.
              </div>
              {o.assigned_sources.length > 0 && (
                <div className="flex flex-wrap items-center gap-1">
                  {o.assigned_sources.slice(0, 4).map((s) => (
                    <span key={s.source_id} className="inline-flex items-center gap-1 rounded border border-line bg-white px-1.5 py-0.5 text-[11px] text-slate-700">
                      {s.name}
                    </span>
                  ))}
                  {o.assigned_sources.length > 4 && <span className="text-[11px] text-slate-500">+{o.assigned_sources.length - 4}</span>}
                </div>
              )}
            </div>

            <div className="mt-auto flex flex-wrap items-center gap-2 border-t border-line bg-[#FAFBFD] px-4 py-2.5">
              <button type="button" className="f-btn-primary f-btn-sm" onClick={() => setBench(o.owner_id)} data-testid={`owner-workbench-${o.owner_id}`}>
                <ClipboardList className="h-3 w-3" /> เปิดโต๊ะงาน ตรวจที่มาข้อมูล
              </button>
              {busy?.endsWith(o.owner_id) && <Loader2 className="h-3.5 w-3.5 animate-spin text-slate-400" />}
              <OverflowMenu
                className="ml-auto"
                testId={`owner-menu-${o.owner_id}`}
                label="ตัวเลือกเพิ่มเติม (ทำเองเมื่อจำเป็น)"
                items={[
                  {
                    label: "ดึงข้อมูลตอนนี้ (Sync)",
                    hint: "Manual · ระบบดึงอัตโนมัติอยู่แล้ว",
                    testId: `owner-sync-${o.owner_id}`,
                    disabled: !canEdit || busy === `sync-${o.owner_id}`,
                    onClick: () => void sync(o),
                  },
                  {
                    label: "ประมวลผลใหม่",
                    hint: "Manual · ทำซ้ำขั้นคัดกรองถึงสร้างโอกาส",
                    testId: `owner-reprocess-${o.owner_id}`,
                    disabled: !canEdit || busy === `re-${o.owner_id}`,
                    onClick: () => void reprocess(o),
                  },
                  {
                    label: "มอบหมายแหล่ง / คลัง",
                    testId: `owner-assign-${o.owner_id}`,
                    disabled: !canEdit,
                    separated: true,
                    onClick: () => setAssigning(o),
                  },
                  {
                    label: "แก้ไขข้อมูลเจ้าของ",
                    testId: `owner-edit-${o.owner_id}`,
                    disabled: !canEdit,
                    onClick: () => {
                      setEditing(o);
                      setFormOpen(true);
                    },
                  },
                ]}
              />
            </div>
          </article>
        ))}
      </div>

      <OwnerFormModal
        actor={actor}
        open={formOpen}
        owner={editing}
        onClose={() => setFormOpen(false)}
        onSaved={(m) => {
          flash(m);
          void load();
        }}
      />
      <AssignModal
        actor={actor}
        owner={assigning}
        onClose={() => setAssigning(null)}
        onDone={(m) => {
          flash(m);
          void load();
        }}
      />
      {benchOwner && (
        <OwnerWorkbench
          actor={actor}
          owner={benchOwner}
          onClose={() => setBench(null)}
          onNotice={(m, t) => flash(m, t ?? "success")}
          onChanged={() => void load()}
        />
      )}
    </div>
  );
};
