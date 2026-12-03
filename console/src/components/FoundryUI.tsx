import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Bot,
  Check,
  ChevronDown,
  Download,
  ExternalLink,
  FileSearch,
  FileText,
  Globe,
  GitMerge,
  HardDrive,
  Link2,
  Loader2,
  MessageCircle,
  MoreHorizontal,
  Radar,
  RefreshCw,
  Server,
  Upload,
  X,
} from "lucide-react";
import {
  AssetKind,
  AuthUser,
  DataAssetRow,
  IngestionMethod,
  LineageDetail,
  LooseRecord,
  OwnerRef,
  fetchDataOwners,
  downloadRawInput,
  fetchLineage,
  hostnameOf,
  normalizeAsset,
  patchDataAsset,
  reprocessAsset,
  shortTime,
} from "../api";
import { useStudio } from "./StudioContext";
import { AUTO_STATUS_TEXT, CHANNEL_TH, INTERNAL_DB_LABELS, SOURCE_KIND_TH, STAGE_TH } from "../constants";

/* ------------------------------------------------------------------ small helpers */

export const cx = (...parts: Array<string | false | null | undefined>): string => parts.filter(Boolean).join(" ");

const str = (v: unknown, d = ""): string => (v === null || v === undefined ? d : typeof v === "string" ? v : String(v));

/** Read the first present key of a loose record as string. */
export const pick = (rec: LooseRecord | null | undefined, ...keys: string[]): string => {
  if (!rec) return "";
  for (const k of keys) {
    const v = rec[k];
    if (v !== undefined && v !== null && v !== "") return str(v);
  }
  return "";
};

export const initialsOf = (name: string): string => {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return Array.from(parts[0]).slice(0, 2).join("").toUpperCase();
  return (Array.from(parts[0])[0] + Array.from(parts[1])[0]).toUpperCase();
};

/* ------------------------------------------------------------------ status pill */

export type Tone = "healthy" | "warning" | "error" | "neutral" | "info";

const TONE_CLASS: Record<Tone, string> = {
  healthy: "border-[#A7D7B9] bg-[#E6F4EA] text-[#107C41]",
  warning: "border-[#F5DE9A] bg-[#FFF4CE] text-[#8A5100]",
  error: "border-[#F4B6BB] bg-[#FDE7E9] text-[#C50F1F]",
  neutral: "border-[#E1E4E8] bg-[#F0F2F5] text-[#424242]",
  info: "border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]",
};

export const StatusPill: React.FC<{ tone?: Tone; children: React.ReactNode; className?: string; testId?: string }> = ({
  tone = "neutral",
  children,
  className,
  testId,
}) => (
  <span data-testid={testId} className={cx("f-pill", TONE_CLASS[tone], className)}>
    {children}
  </span>
);

export function toneForStatus(status: string | null | undefined): Tone {
  const v = (status || "").toLowerCase();
  if (["active", "healthy", "stored", "ok", "approved", "resolved", "done"].includes(v)) return "healthy";
  if (["pending", "warning", "degraded", "open", "queued", "parsing", "tagged", "draft", "tested"].includes(v)) return "warning";
  if (["error", "fail", "failed", "unhealthy", "critical", "disabled", "inactive", "rejected"].includes(v)) return "error";
  return "neutral";
}

/* ------------------------------------------------------------------ provenance badges */

const ORIGIN_META: Record<Origin3, { label: string; className: string; Icon: React.ElementType }> = {
  online: { label: "Online", className: "border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]", Icon: Globe },
  on_prem: { label: "On-Premises", className: "border-[#A7D7B9] bg-[#E6F4EA] text-[#107C41]", Icon: Server },
  hybrid: { label: "Hybrid / Fused", className: "border-[#DDD6FE] bg-[#F3EFFE] text-[#6B21A8]", Icon: GitMerge },
};
type Origin3 = "online" | "on_prem" | "hybrid";

export const normalizeOrigin = (o: string | null | undefined): Origin3 => {
  const v = (o || "").toLowerCase().replace(/[-\s]/g, "_");
  if (v === "on_prem" || v === "onprem" || v === "on_premises" || v === "internal") return "on_prem";
  if (v === "hybrid" || v === "fused") return "hybrid";
  return "online";
};

export const OriginBadge: React.FC<{ origin?: string | null; compact?: boolean; className?: string }> = ({
  origin,
  compact,
  className,
}) => {
  const key = normalizeOrigin(origin);
  const { label, className: cls, Icon } = ORIGIN_META[key];
  return (
    <span data-origin={key} className={cx("f-pill", cls, className)} title={label}>
      <Icon className="h-3 w-3 shrink-0" />
      {compact ? (key === "on_prem" ? "On-Prem" : key === "hybrid" ? "Hybrid" : "Online") : label}
    </span>
  );
};

export const originColor = (origin: string | null | undefined): { fill: string; stroke: string; text: string } => {
  const k = normalizeOrigin(origin);
  if (k === "on_prem") return { fill: "#E6F4EA", stroke: "#107C41", text: "#107C41" };
  if (k === "hybrid") return { fill: "#F3EFFE", stroke: "#6B21A8", text: "#6B21A8" };
  return { fill: "#EBF3FC", stroke: "#0F6CBD", text: "#0F6CBD" };
};

const METHOD_META: Record<string, { label: string; Icon: React.ElementType }> = {
  upload: { label: "Upload", Icon: Upload },
  linked_site: { label: "Linked Site", Icon: Link2 },
  ai_agent: { label: "AI Agent", Icon: Bot },
  web_monitor: { label: "Web Monitor", Icon: Radar },
  line_webhook: { label: "LINE Webhook", Icon: MessageCircle },
};

export const MethodBadge: React.FC<{ method?: IngestionMethod | string | null; format?: string | null; className?: string }> = ({
  method,
  format,
  className,
}) => {
  const meta = method ? METHOD_META[method] : undefined;
  const Icon = meta?.Icon ?? FileText;
  const fmt = (format || "").replace(/^\./, "").toUpperCase();
  return (
    <span className={cx("inline-flex items-center gap-1", className)}>
      {(meta || method) && (
        <span className="f-pill border-[#E1E4E8] bg-[#F0F2F5] text-[#424242]">
          <Icon className="h-3 w-3" />
          {meta?.label ?? str(method)}
        </span>
      )}
      {fmt && <span className="f-pill border-[#E1E4E8] bg-white font-mono text-[10px] text-slate-600">{fmt}</span>}
    </span>
  );
};

export const SourceLinkPill: React.FC<{
  url?: string | null;
  fileName?: string | null;
  minioKey?: string | null;
  className?: string;
  max?: number;
}> = ({ url, fileName, minioKey, className, max = 34 }) => {
  if (url && url.startsWith("http")) {
    const host = hostnameOf(url);
    return (
      <a
        href={url}
        target="_blank"
        rel="noopener noreferrer"
        title={url}
        onClick={(e) => e.stopPropagation()}
        className={cx(
          "inline-flex max-w-full items-center gap-1 rounded-full border border-[#B4D6FA] bg-white px-2 py-0.5 text-[11px] font-semibold text-[#0F6CBD] hover:bg-[#EBF3FC] hover:text-[#115EA3]",
          className
        )}
      >
        <span className="truncate">{host.length > max ? `${host.slice(0, max)}…` : host}</span>
        <ExternalLink className="h-3 w-3 shrink-0" />
      </a>
    );
  }
  const label = fileName || (minioKey ? minioKey.split("/").pop() : "") || "";
  if (label) {
    return (
      <span
        title={minioKey || label}
        className={cx(
          "inline-flex max-w-full items-center gap-1 rounded-full border border-[#A7D7B9] bg-[#E6F4EA] px-2 py-0.5 text-[11px] font-semibold text-[#107C41]",
          className
        )}
      >
        <HardDrive className="h-3 w-3 shrink-0" />
        <span className="truncate">{label.length > max ? `${label.slice(0, max)}…` : label}</span>
        <span className="font-normal opacity-70">MinIO</span>
      </span>
    );
  }
  return <span className={cx("text-[11px] text-slate-400", className)}>ไม่มีลิงก์ต้นทาง</span>;
};

/* ------------------------------------------------------------------ owners */

/** Loads the owner list once per mount for owner dropdowns (graceful: [] on failure). */
export function useOwnerOptions(actor: AuthUser | null, version = 0): OwnerRef[] {
  const [owners, setOwners] = useState<OwnerRef[]>([]);
  useEffect(() => {
    let alive = true;
    fetchDataOwners(actor, { status: "active" })
      .then((r) => {
        if (alive) setOwners(r.items.map((o) => ({ owner_id: o.owner_id, name: o.name, email: o.email })));
      })
      .catch(() => {
        if (alive) setOwners([]);
      });
    return () => {
      alive = false;
    };
  }, [actor, version]);
  return owners;
}

export const OwnerBadge: React.FC<{
  owner?: OwnerRef | null;
  ownerName?: string | null;
  ownerId?: string | null;
  canEdit?: boolean;
  owners?: OwnerRef[];
  onReassign?: (ownerId: string | null) => void | Promise<void>;
  onOpen?: (ownerId: string) => void;
  className?: string;
  testId?: string;
}> = ({ owner, ownerName, ownerId, canEdit, owners = [], onReassign, onOpen, className, testId }) => {
  const id = owner?.owner_id ?? ownerId ?? "";
  const name = owner?.name ?? ownerName ?? "";
  const [busy, setBusy] = useState(false);
  return (
    <span className={cx("inline-flex max-w-full items-center gap-1.5", className)} data-testid={testId}>
      {name ? (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            if (id && onOpen) onOpen(id);
          }}
          className={cx(
            "inline-flex min-w-0 items-center gap-1.5 rounded-full border border-[#E1E4E8] bg-white py-0.5 pl-0.5 pr-2 text-[11px] font-medium text-slate-800",
            onOpen ? "hover:border-[#0F6CBD] hover:bg-[#EBF3FC]" : "cursor-default"
          )}
          title={owner?.email || name}
        >
          <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#0F6CBD] text-[9px] font-bold text-white">
            {initialsOf(name)}
          </span>
          <span className="truncate">{name}</span>
        </button>
      ) : (
        <span className="f-pill border-[#F5DE9A] bg-[#FFF4CE] text-[#8A5100]">
          <AlertTriangle className="h-3 w-3" /> ยังไม่มีเจ้าของ
        </span>
      )}
      {canEdit && onReassign && (
        <select
          aria-label="มอบหมายเจ้าของข้อมูล"
          value={id}
          disabled={busy}
          onClick={(e) => e.stopPropagation()}
          onChange={async (e) => {
            setBusy(true);
            try {
              await onReassign(e.target.value || null);
            } finally {
              setBusy(false);
            }
          }}
          className="max-w-[130px] rounded-md border border-slate-300 bg-white px-1 py-0.5 text-[11px] text-slate-700"
        >
          <option value="">— ไม่ระบุ —</option>
          {owners.map((o) => (
            <option key={o.owner_id} value={o.owner_id}>
              {o.name}
            </option>
          ))}
          {id && !owners.some((o) => o.owner_id === id) && <option value={id}>{name || id}</option>}
        </select>
      )}
    </span>
  );
};

/* ------------------------------------------------------------------ lineage stepper */

const STEP_LABELS = [
  { n: 1, short: "S1", label: "Ingest" },
  { n: 2, short: "S2", label: "Raw" },
  { n: 3, short: "S3", label: "Tag" },
  { n: 4, short: "S4", label: "Graph" },
  { n: 5, short: "S5", label: "Delta" },
  { n: 6, short: "S6", label: "Signal" },
  { n: 7, short: "S7", label: "Opp" },
];

const STAGE_KEY_ALIASES: Record<number, string[]> = {
  1: ["ingest", "stored"],
  2: ["raw", "parsed"],
  3: ["tagged", "indexed"],
  4: ["graph"],
  5: ["delta"],
  6: ["signal"],
  7: ["opportunity", "ontology"],
};

const STAGE_NAME_ORDER: Record<string, number> = {
  ingest: 1,
  stored: 1,
  raw: 2,
  parsed: 2,
  tagged: 3,
  indexed: 3,
  graph: 4,
  delta: 5,
  signal: 6,
  ontology: 7,
  opportunity: 7,
};

export function stepDone(
  stages: Record<string, boolean> | null | undefined,
  stage: number | string | null | undefined,
  n: number
): boolean {
  const map = stages ?? {};
  const aliases = STAGE_KEY_ALIASES[n] ?? [];
  for (const key of aliases) {
    if (key in map && map[key]) return true;
  }
  for (const [k, v] of Object.entries(map)) {
    const m = /(\d+)\s*$/.exec(k);
    if (m && Number(m[1]) === n) return Boolean(v);
  }
  if (Object.keys(map).length > 0) return false;
  const named = STAGE_NAME_ORDER[str(stage).toLowerCase()];
  if (named !== undefined) return n <= named;
  const cur = typeof stage === "number" ? stage : Number.parseInt(str(stage), 10);
  return Number.isFinite(cur) ? n <= cur : false;
}

export const LineageStepper: React.FC<{
  stages?: Record<string, boolean> | null;
  stage?: number | string | null;
  className?: string;
}> = ({ stages, stage, className }) => (
  <div className={cx("flex items-center gap-0.5", className)} data-testid="lineage-stepper" aria-label="Lineage pipeline progress">
    {STEP_LABELS.map((s, i) => {
      const done = stepDone(stages, stage, s.n);
      return (
        <React.Fragment key={s.n}>
          <span
            title={`${s.short} ${s.label}${done ? " ✓" : ""}`}
            className={cx(
              "inline-flex items-center gap-0.5 rounded px-1 py-0.5 text-[10px] font-semibold leading-none",
              done ? "bg-[#E6F4EA] text-[#107C41]" : "bg-[#F0F2F5] text-slate-400"
            )}
          >
            {done && <Check className="h-2.5 w-2.5" />}
            {s.short}
          </span>
          {i < STEP_LABELS.length - 1 && <span className={cx("h-px w-1.5", done ? "bg-[#A7D7B9]" : "bg-slate-200")} />}
        </React.Fragment>
      );
    })}
  </div>
);

/* ------------------------------------------------------------------ layout bits */

export const PageHeader: React.FC<{ title: string; subtitle?: React.ReactNode; actions?: React.ReactNode; icon?: React.ReactNode }> = ({
  title,
  subtitle,
  actions,
  icon,
}) => (
  <div className="flex flex-wrap items-end justify-between gap-3">
    <div className="flex items-start gap-3">
      {icon && <div className="mt-0.5 flex h-9 w-9 items-center justify-center rounded-md bg-[#EBF3FC] text-[#0F6CBD]">{icon}</div>}
      <div>
        <h2 className="f-title">{title}</h2>
        {subtitle && <p className="f-subtitle mt-0.5">{subtitle}</p>}
      </div>
    </div>
    {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
  </div>
);

export const KpiTile: React.FC<{
  label: string;
  value: React.ReactNode;
  hint?: string;
  tone?: Tone;
  testId?: string;
  icon?: React.ReactNode;
}> = ({ label, value, hint, tone = "neutral", testId, icon }) => (
  <div className="f-card px-3.5 py-3" data-testid={testId}>
    <div className="flex items-center justify-between gap-2">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
      {icon && <span className="text-slate-400">{icon}</span>}
    </div>
    <div
      className={cx(
        "mt-1 text-[22px] font-semibold leading-none tabular-nums",
        tone === "error" ? "text-[#C50F1F]" : tone === "warning" ? "text-[#8A5100]" : tone === "healthy" ? "text-[#107C41]" : tone === "info" ? "text-[#0F6CBD]" : "text-slate-900"
      )}
    >
      {value}
    </div>
    {hint && <div className="mt-1 text-[11px] text-slate-500">{hint}</div>}
  </div>
);

export const Notice: React.FC<{ tone?: "success" | "error" | "info" | "warning"; children: React.ReactNode; testId?: string; onClose?: () => void }> = ({
  tone = "info",
  children,
  testId,
  onClose,
}) => {
  const cls =
    tone === "success"
      ? "border-[#A7D7B9] bg-[#E6F4EA] text-[#107C41]"
      : tone === "error"
        ? "border-[#F4B6BB] bg-[#FDE7E9] text-[#C50F1F]"
        : tone === "warning"
          ? "border-[#F5DE9A] bg-[#FFF4CE] text-[#8A5100]"
          : "border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]";
  return (
    <div data-testid={testId} className={cx("flex items-start justify-between gap-3 rounded-md border px-3 py-2 text-[13px]", cls)}>
      <div className="min-w-0 flex-1">{children}</div>
      {onClose && (
        <button type="button" onClick={onClose} aria-label="ปิดข้อความ" className="opacity-70 hover:opacity-100">
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
};

export const EmptyState: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="rounded-md border border-dashed border-slate-300 bg-[#FAFBFD] px-4 py-6 text-center text-[13px] text-slate-500">{children}</div>
);

/* ------------------------------------------------------------------ slide-over drawer */

export const SlideOverDrawer: React.FC<{
  open: boolean;
  onClose: () => void;
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  headerActions?: React.ReactNode;
  width?: string;
  testId?: string;
  zIndex?: number;
  children: React.ReactNode;
}> = ({ open, onClose, title, subtitle, headerActions, width = "max-w-[720px]", testId, zIndex = 50, children }) => {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0" style={{ zIndex }} role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-slate-900/30" onClick={onClose} data-testid={testId ? `${testId}-backdrop` : undefined} />
      <aside
        data-testid={testId}
        className={cx("absolute inset-y-0 right-0 flex w-full flex-col border-l border-line bg-white shadow-drawer", width)}
      >
        <header className="sticky top-0 z-10 flex items-start justify-between gap-3 border-b border-line bg-white px-5 py-3">
          <div className="min-w-0">
            <div className="truncate text-[15px] font-semibold text-slate-900">{title}</div>
            {subtitle && <div className="mt-0.5 text-[12px] text-slate-500">{subtitle}</div>}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {headerActions}
            <button type="button" onClick={onClose} aria-label="ปิด" className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100">
              <X className="h-4 w-4" />
            </button>
          </div>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto bg-[#F5F6F8] px-5 py-4">{children}</div>
      </aside>
    </div>
  );
};

/* ------------------------------------------------------------------ modal */

export const Modal: React.FC<{
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  testId?: string;
  width?: string;
}> = ({ open, onClose, title, children, footer, testId, width = "max-w-xl" }) => {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center p-4" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-slate-900/40" onClick={onClose} />
      <div data-testid={testId} className={cx("relative flex max-h-[90vh] w-full flex-col rounded-lg border border-line bg-white shadow-xl", width)}>
        <div className="flex items-center justify-between border-b border-line px-5 py-3">
          <h3 className="text-[15px] font-semibold text-slate-900">{title}</h3>
          <button type="button" onClick={onClose} aria-label="ปิด" className="rounded-md p-1 text-slate-500 hover:bg-slate-100">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <div className="flex items-center justify-end gap-2 border-t border-line bg-[#FAFBFD] px-5 py-3">{footer}</div>}
      </div>
    </div>
  );
};

/* ------------------------------------------------------------------ calm automation + input-first helpers */

/** Calm "it runs by itself" pill. Replaces rows of manual Run / Test / Approve buttons. */
export const AutoPill: React.FC<{ children?: React.ReactNode; tone?: Tone; className?: string; testId?: string }> = ({
  children = AUTO_STATUS_TEXT,
  tone = "healthy",
  className,
  testId,
}) => (
  <StatusPill tone={tone} className={className} testId={testId}>
    <span className={cx("h-1.5 w-1.5 rounded-full", tone === "healthy" ? "bg-[#107C41]" : tone === "warning" ? "bg-[#C47F00]" : "bg-slate-400")} />
    {children}
  </StatusPill>
);

export interface MenuItem {
  label: React.ReactNode;
  onClick: () => void;
  testId?: string;
  disabled?: boolean;
  /** Small grey caption under the label, e.g. "ใช้เมื่อจำเป็นเท่านั้น (Manual)". */
  hint?: string;
  danger?: boolean;
  /** Draws a divider above the item. */
  separated?: boolean;
}

/** Quiet "⋯" overflow menu: manual overrides live here, never as loud buttons on every card or row. */
export const OverflowMenu: React.FC<{ items: MenuItem[]; testId?: string; label?: string; align?: "left" | "right"; className?: string }> = ({
  items,
  testId,
  label = "ตัวเลือกเพิ่มเติม",
  align = "right",
  className,
}) => {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return (
    <span ref={ref} className={cx("relative inline-block", className)} onClick={(e) => e.stopPropagation()}>
      <button
        type="button"
        data-testid={testId}
        aria-label={label}
        title={label}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-transparent text-slate-500 hover:border-slate-300 hover:bg-white hover:text-slate-800"
      >
        <MoreHorizontal className="h-4 w-4" />
      </button>
      {open && (
        <div
          role="menu"
          className={cx(
            "absolute z-40 mt-1 w-64 overflow-hidden rounded-md border border-line bg-white py-1 shadow-drawer",
            align === "right" ? "right-0" : "left-0"
          )}
        >
          {items.map((it, i) => (
            <button
              key={i}
              type="button"
              role="menuitem"
              data-testid={it.testId}
              disabled={it.disabled}
              onClick={() => {
                setOpen(false);
                it.onClick();
              }}
              className={cx(
                "block w-full px-3 py-2 text-left text-[13px] hover:bg-[#F5F6F8] disabled:cursor-not-allowed disabled:opacity-40",
                it.separated && "border-t border-line",
                it.danger ? "text-[#C50F1F]" : "text-slate-800"
              )}
            >
              <span className="block font-medium">{it.label}</span>
              {it.hint && <span className="block text-[11px] font-normal text-slate-500">{it.hint}</span>}
            </button>
          ))}
        </div>
      )}
    </span>
  );
};

const TONE_FOR_STAGE: Record<string, Tone> = { neutral: "neutral", info: "info", healthy: "healthy", warning: "warning" };

/** Plain-Thai pipeline status instead of the cryptic S1…S7 boxes. */
export const StagePill: React.FC<{ asset: Pick<DataAssetRow, "asset_kind" | "stage">; className?: string }> = ({ asset, className }) => {
  const key = typeof asset.stage === "string" ? asset.stage : "raw";
  const meta = asset.asset_kind === "on_prem" && key !== "graph" ? { label: "เก็บเข้าคลังแล้ว", tone: "neutral" as const } : STAGE_TH[key] ?? STAGE_TH.raw;
  return (
    <StatusPill tone={TONE_FOR_STAGE[meta.tone]} className={className}>
      {meta.label}
    </StatusPill>
  );
};

/** "เว็บข่าวออนไลน์" / "ไฟล์อัปโหลด" / "คลังภายในองค์กร": where the input came from, in plain Thai. */
export function sourceKindLabel(a: Pick<DataAssetRow, "asset_kind" | "ingestion_method" | "bucket">): string {
  if (a.asset_kind === "on_prem") return `คลังภายในองค์กร${a.bucket ? ` · ${INTERNAL_DB_LABELS[a.bucket] || a.bucket}` : ""}`;
  return SOURCE_KIND_TH[String(a.ingestion_method)] ?? "แหล่งข้อมูลออนไลน์";
}

/** Authenticated download of the ORIGINAL input (real href kept so the link can be opened / copied). */
export const DownloadRawLink: React.FC<{
  actor: AuthUser | null;
  kind: AssetKind;
  id: string;
  fileName?: string | null;
  label?: string;
  className?: string;
  testId?: string;
  href?: string;
}> = ({ actor, kind, id, fileName, label = "ดาวน์โหลดไฟล์ต้นฉบับ", className, testId, href }) => {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const link = href ?? `/api/v1/data-assets/${kind}/${encodeURIComponent(id)}/raw?download=1`;
  return (
    <a
      href={link}
      data-testid={testId}
      download={fileName || undefined}
      title={failed ? "ดาวน์โหลดไม่สำเร็จ ลองอีกครั้ง" : fileName || label}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        setBusy(true);
        setFailed(false);
        downloadRawInput(actor, kind, id, fileName || id)
          .catch(() => setFailed(true))
          .finally(() => setBusy(false));
      }}
      className={cx("f-btn", className)}
    >
      {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
      {failed ? "ลองดาวน์โหลดอีกครั้ง" : label}
    </a>
  );
};

/** The real original wording, clamped to a few lines, with a quiet empty state. */
export const InputPreview: React.FC<{ text?: string | null; lines?: 2 | 3; className?: string; testId?: string }> = ({ text, lines = 2, className, testId }) => (
  <p
    data-testid={testId}
    className={cx(lines === 2 ? "line-clamp-2" : "line-clamp-3", "text-[12px] leading-relaxed text-slate-600", !text && "italic text-slate-400", className)}
  >
    {text || "ยังไม่มีข้อความตัวอย่าง — เปิดดูข้อมูลดิบเพื่อตรวจต้นฉบับ"}
  </p>
);

const SOURCE_KIND_NOTE: Record<string, string> = {
  original: "ลิงก์ข่าวต้นฉบับ",
  provenance: "ไฟล์ต้นฉบับจากผู้เผยแพร่",
  hub: "หน้าสรุปของแหล่งข่าวต้นทาง",
  reference: "แหล่งอ้างอิงทางการ",
};

/** Full, human-readable clickable URL of the original source (opens the real website in a new tab). */
export const SourceUrlLink: React.FC<{ url?: string | null; kind?: string | null; className?: string; testId?: string }> = ({ url, kind, className, testId }) => {
  if (!url || !url.startsWith("http")) return null;
  const note = SOURCE_KIND_NOTE[String(kind)] ?? "ลิงก์ต้นทาง";
  return (
    <a
      href={url}
      data-testid={testId}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(e) => e.stopPropagation()}
      title={url}
      aria-label={`เปิดต้นฉบับ: ${note}`}
      className={cx("group inline-flex max-w-full items-start gap-1.5 text-[12px] text-[#0F6CBD] hover:text-[#115EA3]", className)}
    >
      <ExternalLink className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <span className="min-w-0">
        <span className="block text-[10px] font-semibold uppercase tracking-wide text-slate-500">{note}</span>
        <span className="block break-all underline decoration-[#B4D6FA] underline-offset-2 group-hover:decoration-[#0F6CBD]">{url}</span>
      </span>
    </a>
  );
};

/** One compact "Input" line used on cards: title, 2-line real excerpt, clickable source or file badge. */
export const InputSourceStrip: React.FC<{
  actor: AuthUser | null;
  title?: string | null;
  preview?: string | null;
  url?: string | null;
  urlKind?: string | null;
  kind?: AssetKind | null;
  id?: string | null;
  fileName?: string | null;
  origin?: string | null;
  ownerName?: string | null;
  label?: string;
  testId?: string;
  openLabel?: string;
}> = ({ title, preview, url, urlKind, kind, id, fileName, origin, ownerName, label = "ที่มาของข้อมูลดิบ (Input Source)", testId, openLabel = "ดูข้อมูลดิบต้นฉบับ" }) => {
  const { openLineage } = useStudio();
  return (
    <div data-testid={testId} className="rounded-md border border-[#B4D6FA] bg-[#F4F9FE] px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[10px] font-semibold uppercase tracking-wide text-[#0F6CBD]">{label}</span>
        {origin && <OriginBadge origin={origin} compact />}
        {ownerName && <span className="text-[11px] text-slate-600">ผู้ดูแล: {ownerName}</span>}
        {kind && id && (
          <button type="button" className="f-btn f-btn-sm ml-auto" onClick={() => openLineage(kind, id)} data-testid={testId ? `${testId}-open` : undefined}>
            <FileSearch className="h-3 w-3" /> {openLabel}
          </button>
        )}
      </div>
      {title && <div className="mt-1 line-clamp-1 text-[13px] font-medium text-slate-900">{title}</div>}
      <InputPreview text={preview} className="mt-0.5" />
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        {url ? <SourceUrlLink url={url} kind={urlKind} /> : fileName ? <SourceLinkPill fileName={fileName} /> : <span className="text-[11px] text-slate-500">{kind && id ? "ไฟล์/ข้อมูลที่ส่งเข้าระบบเอง — กด “ดูข้อมูลดิบต้นฉบับ” เพื่อเปิดหรือดาวน์โหลด" : "ไม่มีลิงก์ภายนอก (ข้อมูลภายในองค์กร)"}</span>}
      </div>
    </div>
  );
};

/* ------------------------------------------------------------------ raw input & traceability drawer */

const FlowNode: React.FC<{ title: string; value?: React.ReactNode; sub?: React.ReactNode; active: boolean; tone?: "blue" | "green" | "purple" }> = ({
  title,
  value,
  sub,
  active,
  tone = "blue",
}) => {
  const border = !active ? "border-slate-200 bg-white text-slate-400" : tone === "green" ? "border-[#A7D7B9] bg-[#E6F4EA] text-[#107C41]" : tone === "purple" ? "border-[#DDD6FE] bg-[#F3EFFE] text-[#6B21A8]" : "border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]";
  return (
    <div className={cx("min-w-[92px] flex-1 rounded-md border px-2.5 py-2 text-center", border)}>
      <div className="text-[10px] font-semibold uppercase tracking-wide opacity-80">{title}</div>
      <div className="mt-0.5 text-[15px] font-semibold tabular-nums leading-tight">{value ?? "—"}</div>
      {sub && <div className="mt-0.5 truncate text-[10px] opacity-80">{sub}</div>}
    </div>
  );
};

const Arrow = () => <ArrowRight className="h-3.5 w-3.5 shrink-0 text-slate-300" />;

const Section: React.FC<{ title: string; count?: number; children: React.ReactNode }> = ({ title, count, children }) => (
  <section className="rounded-md border border-line bg-[#FAFBFD] p-3">
    <div className="mb-2 flex items-center justify-between">
      <h4 className="f-section-title">{title}</h4>
      {count !== undefined && <span className="text-[11px] tabular-nums text-slate-500">{count}</span>}
    </div>
    {children}
  </section>
);

const Meta: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <>
    <dt className="text-slate-500">{label}</dt>
    <dd className="min-w-0 text-slate-900">{children}</dd>
  </>
);

export const LineageInspectorDrawer: React.FC<{
  actor: AuthUser;
  kind: AssetKind;
  assetId: string;
  onClose: () => void;
  onChanged?: () => void;
}> = ({ actor, kind, assetId, onClose, onChanged }) => {
  const { openOwner } = useStudio();
  const [detail, setDetail] = useState<LineageDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);
  const owners = useOwnerOptions(actor);
  const canEdit = actor.role !== "viewer";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setDetail(await fetchLineage(actor, kind, assetId));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดข้อมูลต้นฉบับไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  }, [actor, kind, assetId]);

  useEffect(() => {
    void load();
  }, [load, version]);

  const asset: DataAssetRow | null = useMemo(() => {
    if (!detail) return null;
    const base = (detail.asset ?? {}) as Partial<DataAssetRow>;
    return normalizeAsset({ asset_kind: kind, asset_id: assetId, stages_completed: detail.stages_completed, ...base });
  }, [detail, kind, assetId]);

  const reassign = async (ownerId: string | null) => {
    setError(null);
    try {
      await patchDataAsset(actor, kind, assetId, { owner_id: ownerId });
      setNotice("เปลี่ยนเจ้าของข้อมูลแล้ว");
      setVersion((v) => v + 1);
      onChanged?.();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "เปลี่ยนเจ้าของไม่สำเร็จ");
    }
  };

  const reprocess = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await reprocessAsset(actor, assetId);
      setNotice("ส่งเข้าคิวประมวลผลใหม่แล้ว (Manual)");
      setTimeout(() => setVersion((v) => v + 1), 1500);
      onChanged?.();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "ประมวลผลใหม่ไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  const sc = detail?.stages_completed ?? {};
  const taggedRows: LooseRecord[] = Array.isArray(detail?.tagged) ? (detail?.tagged as LooseRecord[]) : detail?.tagged ? [detail.tagged as LooseRecord] : [];
  const rawKeywords: unknown[] =
    (asset?.keywords?.length ?? 0) > 0
      ? asset!.keywords
      : Array.isArray(taggedRows[0]?.keywords)
        ? (taggedRows[0].keywords as unknown[])
        : [];
  const keywords = rawKeywords
    .map((k) => (typeof k === "string" ? k : pick(k as LooseRecord, "term", "name")))
    .filter(Boolean);
  const minio = asset?.minio_keys?.length ? asset.minio_keys : detail?.s3_key ? [String(detail.s3_key)] : [];
  const isOnPrem = kind === "on_prem";
  const graphNodes = isOnPrem && (detail?.linked_neo4j_nodes?.length ?? 0) > 0 ? detail!.linked_neo4j_nodes! : detail?.graph_nodes ?? [];
  const signals = isOnPrem && (detail?.matched_signals?.length ?? 0) > 0 ? detail!.matched_signals! : detail?.signals ?? [];
  const opps = isOnPrem && (detail?.matched_opportunities?.length ?? 0) > 0 ? detail!.matched_opportunities! : detail?.opportunities ?? [];
  const deltas = detail?.regulatory_deltas ?? [];
  const entityNames = Array.from(new Set(graphNodes.map((g) => pick(g, "name", "id")).filter(Boolean)));

  const sourceUrl = detail?.source_url ?? asset?.source_url ?? null;
  const sourceKind = detail?.source_url_kind ?? asset?.source_url_kind ?? "original";
  const fileName = detail?.filename ?? asset?.filename ?? null;
  const rawText =
    detail?.raw_text?.trim() ||
    pick(detail?.raw_record, "clean_text") ||
    (isOnPrem && detail?.fields ? JSON.stringify(detail.fields, null, 2) : "");
  const hasOutputs = keywords.length + entityNames.length + signals.length + deltas.length + opps.length > 0;
  const downloadHref = detail?.raw_download_url ?? `/api/v1/data-assets/${kind}/${encodeURIComponent(assetId)}/raw?download=1`;

  return (
    <SlideOverDrawer
      open
      onClose={onClose}
      testId="lineage-drawer"
      zIndex={60}
      width="max-w-[760px]"
      title={
        <span className="flex items-center gap-2">
          <OriginBadge origin={asset?.data_origin ?? (isOnPrem ? "on_prem" : "online")} />
          <span className="truncate">{asset?.title || "ข้อมูลดิบและที่มา"}</span>
        </span>
      }
      subtitle="ต้นฉบับที่ป้อนเข้าระบบ และผลลัพธ์ที่ระบบวิเคราะห์ให้อัตโนมัติ"
      headerActions={
        <button type="button" className="f-btn f-btn-sm" onClick={() => setVersion((v) => v + 1)} aria-label="รีเฟรชข้อมูล">
          <RefreshCw className={cx("h-3.5 w-3.5", loading && "animate-spin")} />
        </button>
      }
    >
      <div className="space-y-3">
        {error && <Notice tone="error">{error}</Notice>}
        {notice && <Notice tone="success" onClose={() => setNotice(null)}>{notice}</Notice>}
        {loading && !detail && (
          <div className="flex items-center gap-2 py-10 text-[13px] text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin" /> กำลังโหลดข้อมูลต้นฉบับ…
          </div>
        )}
        {detail && asset && (
          <>
            {/* ① the actual input ---------------------------------------------------------------- */}
            <section className="rounded-lg border-2 border-[#B4D6FA] bg-white p-4 shadow-card" data-testid="raw-input-section">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="flex items-center gap-2 text-[14px] font-semibold text-slate-900">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#0F6CBD] text-[11px] text-white">1</span>
                  ต้นฉบับข้อมูลดิบ (Raw Input & Source)
                </h3>
                <StagePill asset={asset} />
              </div>

              <div className="mt-3 flex flex-wrap items-center gap-2">
                {sourceUrl && sourceUrl.startsWith("http") && (
                  <a className="f-btn-primary" href={sourceUrl} target="_blank" rel="noopener noreferrer" data-testid="raw-open-source-link">
                    <ExternalLink className="h-3.5 w-3.5" /> เปิดลิงก์ต้นฉบับ
                  </a>
                )}
                <DownloadRawLink actor={actor} kind={kind} id={assetId} fileName={fileName} href={downloadHref} testId="raw-download-link" />
                {!sourceUrl && <span className="text-[12px] text-slate-500">ข้อมูลนี้ไม่มีลิงก์เว็บ — ใช้ปุ่มดาวน์โหลดเพื่อรับไฟล์ต้นฉบับ</span>}
              </div>

              {sourceUrl && <SourceUrlLink url={sourceUrl} kind={sourceKind} className="mt-3" testId="raw-source-url" />}

              <dl className="mt-3 grid grid-cols-[110px_1fr] gap-x-3 gap-y-2 text-[13px]">
                <Meta label="ประเภทข้อมูล">
                  <span className="flex flex-wrap items-center gap-1.5">
                    <OriginBadge origin={asset.data_origin} />
                    <span className="text-slate-700">{sourceKindLabel(asset)}</span>
                  </span>
                </Meta>
                <Meta label="ช่องทางรับเข้า">{CHANNEL_TH[asset.channel ?? ""] ?? asset.channel ?? "—"}</Meta>
                <Meta label="วันที่พบข้อมูล">{shortTime(asset.observed_at)}</Meta>
                {(fileName || asset.file_format) && (
                  <Meta label="ไฟล์">
                    <span className="inline-flex flex-wrap items-center gap-1.5">
                      {fileName && <span className="break-all">{fileName}</span>}
                      {asset.file_format && <span className="f-pill border-[#E1E4E8] bg-white font-mono text-[10px] text-slate-600">{asset.file_format.toUpperCase()}</span>}
                    </span>
                  </Meta>
                )}
                <Meta label="เจ้าของข้อมูล">
                  <OwnerBadge
                    owner={asset.owner}
                    canEdit={canEdit}
                    owners={owners}
                    onReassign={reassign}
                    onOpen={(id) => {
                      onClose();
                      openOwner(id);
                    }}
                  />
                </Meta>
              </dl>

              <div className="mt-3">
                <div className="mb-1 flex items-center justify-between">
                  <span className="f-section-title">เนื้อหาต้นฉบับ</span>
                  <span className="text-[11px] text-slate-400">{rawText ? `${rawText.length.toLocaleString("th-TH")} ตัวอักษร` : ""}</span>
                </div>
                <pre
                  data-testid="raw-input-text"
                  className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-md border border-line bg-[#FAFBFD] px-3 py-2.5 font-sans text-[13px] leading-relaxed text-slate-800"
                >
                  {rawText || "ไม่มีข้อความที่อ่านได้ — ใช้ปุ่มดาวน์โหลดเพื่อตรวจไฟล์ต้นฉบับ"}
                </pre>
              </div>
            </section>

            {/* ② what the system produced automatically ----------------------------------------- */}
            <section className="rounded-lg border border-line bg-white p-4 shadow-card" data-testid="auto-output-section">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="flex items-center gap-2 text-[14px] font-semibold text-slate-900">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#107C41] text-[11px] text-white">2</span>
                  ผลลัพธ์ที่ระบบวิเคราะห์ให้อัตโนมัติ
                </h3>
                <AutoPill />
              </div>
              {!hasOutputs && <div className="mt-3"><EmptyState>ระบบกำลังประมวลผลข้อมูลนี้อัตโนมัติ — ผลลัพธ์จะปรากฏที่นี่เมื่อเสร็จ</EmptyState></div>}
              <div className="mt-3 space-y-3 text-[13px]">
                {keywords.length > 0 && (
                  <div>
                    <div className="f-section-title mb-1">คำสำคัญที่พบ</div>
                    <div className="flex flex-wrap gap-1.5">
                      {keywords.map((k) => (
                        <span key={k} className="f-pill border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]">{k}</span>
                      ))}
                    </div>
                  </div>
                )}
                {entityNames.length > 0 && (
                  <div>
                    <div className="f-section-title mb-1">ความสัมพันธ์ที่เชื่อมในกราฟ</div>
                    <div className="flex flex-wrap gap-1.5">
                      {entityNames.slice(0, 24).map((n) => (
                        <span key={n} className="f-pill border-[#DDD6FE] bg-[#F3EFFE] text-[#6B21A8]">{n}</span>
                      ))}
                    </div>
                  </div>
                )}
                {signals.length > 0 && (
                  <div>
                    <div className="f-section-title mb-1">สัญญาณที่ตรวจพบ</div>
                    <div className="space-y-1">
                      {signals.slice(0, 6).map((sg, i) => (
                        <div key={i} className="rounded border border-[#F5DE9A] bg-[#FFF4CE]/60 px-2.5 py-1.5 text-[12px]">
                          {pick(sg, "signal_type", "type") || "สัญญาณ"}
                          {pick(sg, "similarity_pct") && <span className="text-slate-600"> · ความคล้าย {pick(sg, "similarity_pct")}%</span>}
                          {pick(sg, "title") && <span className="text-slate-600"> · {pick(sg, "title")}</span>}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {deltas.length > 0 && (
                  <div>
                    <div className="f-section-title mb-1">สิ่งที่เปลี่ยนในกฎหมาย / มาตรฐาน</div>
                    <div className="space-y-1">
                      {deltas.slice(0, 5).map((d, i) => (
                        <div key={i} className="rounded border border-[#F4B6BB] bg-[#FDE7E9]/50 px-2.5 py-1.5 text-[12px]">
                          <b>{pick(d, "law_id")}</b> มาตรา {pick(d, "section_no")} · {pick(d, "change")}
                          <div className="text-slate-700">{pick(d, "impact_summary")}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {opps.length > 0 && (
                  <div>
                    <div className="f-section-title mb-1">โอกาสทางธุรกิจที่เกี่ยวข้อง</div>
                    <div className="space-y-1">
                      {opps.slice(0, 5).map((o, i) => (
                        <div key={i} className="rounded border border-[#A7D7B9] bg-[#E6F4EA]/60 px-2.5 py-1.5 text-[12px] font-medium text-slate-900">
                          {pick(o, "title", "opportunity_id")}
                          {pick(o, "urgency") && <span className="ml-2 font-normal text-slate-600">ความเร่งด่วน {pick(o, "urgency")}</span>}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </section>

            {/* ③ technical details, collapsed ----------------------------------------------------- */}
            <details className="rounded-lg border border-line bg-white shadow-card" data-testid="lineage-tech-details">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-4 py-3 text-[13px] font-semibold text-slate-700">
                <span className="flex items-center gap-2">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-slate-400 text-[11px] text-white">3</span>
                  รายละเอียดเชิงเทคนิค (สำหรับผู้ดูแลระบบ)
                </span>
                <ChevronDown className="h-4 w-4 text-slate-400" />
              </summary>
              <div className="space-y-3 border-t border-line bg-[#F5F6F8] p-4">
                <Section title="Pipeline progress">
                  <LineageStepper stages={sc} stage={asset.stage} />
                  <div className="mt-3 flex flex-wrap items-stretch gap-1.5">
                    <FlowNode title="Source" value={isOnPrem ? "Upload" : asset.source_name || asset.source_id || "—"} sub={asset.channel || asset.provider || ""} active tone={isOnPrem ? "green" : "blue"} />
                    <Arrow />
                    <FlowNode title="MinIO" value={minio.length} sub={minio[0]?.split("/").pop()} active={minio.length > 0} tone="green" />
                    <Arrow />
                    <FlowNode title="Chunks" value={detail.chunks.length || asset.counts.chunks} active={detail.chunks.length + asset.counts.chunks > 0} />
                    <Arrow />
                    <FlowNode title="Keywords" value={keywords.length} active={keywords.length > 0} />
                    <Arrow />
                    <FlowNode title="Neo4j" value={`${graphNodes.length}/${detail.graph_edges.length}`} sub="nodes/edges" active={graphNodes.length > 0} tone="purple" />
                    <Arrow />
                    <FlowNode title="Delta" value={deltas.length} active={deltas.length > 0} />
                    <Arrow />
                    <FlowNode title="Signal" value={signals.length} active={signals.length > 0} />
                    <Arrow />
                    <FlowNode title="Opportunity" value={opps.length} active={opps.length > 0} tone="green" />
                  </div>
                </Section>

                <Section title="รหัสอ้างอิงและที่เก็บไฟล์">
                  <dl className="grid grid-cols-[120px_1fr] gap-x-3 gap-y-1.5 text-[12px]">
                    <dt className="text-slate-500">Asset ID</dt>
                    <dd className="break-all font-mono">{kind} · {assetId}</dd>
                    <dt className="text-slate-500">Bucket / Type</dt>
                    <dd>{asset.bucket || "—"} · {asset.type || "—"}{asset.doc_version ? ` · v${asset.doc_version}` : ""}</dd>
                    {(asset.supersedes_id || asset.cites_raw_id) && (
                      <>
                        <dt className="text-slate-500">Version links</dt>
                        <dd className="font-mono text-[11px]">
                          {asset.supersedes_id && <span>supersedes {asset.supersedes_id} </span>}
                          {asset.cites_raw_id && <span>cites {asset.cites_raw_id}</span>}
                        </dd>
                      </>
                    )}
                    {minio.length > 0 && (
                      <>
                        <dt className="text-slate-500">MinIO / S3</dt>
                        <dd className="space-y-1">
                          {minio.map((k) => (
                            <div key={k} className="break-all rounded bg-[#F0F2F5] px-2 py-1 font-mono text-[11px]">{k}</div>
                          ))}
                        </dd>
                      </>
                    )}
                  </dl>
                  <div className="mt-3 border-t border-line pt-3">
                    {!isOnPrem ? (
                      <button type="button" className="f-btn" disabled={!canEdit || busy} onClick={() => void reprocess()} data-testid="lineage-reprocess-btn">
                        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                        ประมวลผลใหม่ (Manual · ใช้เมื่อจำเป็นเท่านั้น)
                      </button>
                    ) : (
                      <span className="text-[12px] text-slate-500">คลังภายในประมวลผลอัตโนมัติเมื่อมีการเพิ่มหรือแก้ไขรายการ</span>
                    )}
                  </div>
                </Section>

                {isOnPrem && detail.fields && Object.keys(detail.fields).length > 0 && (
                  <Section title="ฟิลด์ข้อมูลของรายการภายใน">
                    <dl className="space-y-1 text-[12px]">
                      {Object.entries(detail.fields).map(([k, v]) => (
                        <div key={k} className="grid grid-cols-[120px_1fr] gap-2">
                          <dt className="font-mono text-slate-500">{k}</dt>
                          <dd className="break-words text-slate-800">{Array.isArray(v) ? v.map((x) => (typeof x === "object" ? JSON.stringify(x) : String(x))).join(" · ") : typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
                        </div>
                      ))}
                    </dl>
                  </Section>
                )}

                <Section title="ชิ้นข้อความที่แบ่งไว้ค้นหา (Chunks)" count={detail.chunks.length}>
                  <div className="max-h-48 space-y-1.5 overflow-y-auto">
                    {detail.chunks.slice(0, 12).map((c, i) => (
                      <div key={i} className="rounded border border-line bg-white p-2 text-[12px]">
                        <div className="font-mono text-[10px] text-slate-500">#{pick(c, "ord") || i} · page {pick(c, "page") || "—"} [{pick(c, "start_off")}:{pick(c, "end_off")}]</div>
                        <div className="line-clamp-3 text-slate-700">{pick(c, "text")}</div>
                      </div>
                    ))}
                    {detail.chunks.length === 0 && <div className="text-[12px] text-slate-400">ยังไม่มีข้อมูล</div>}
                  </div>
                </Section>

                <Section title="ความสัมพันธ์ในกราฟ (Neo4j)" count={graphNodes.length + detail.graph_edges.length}>
                  <div className="space-y-1 font-mono text-[11px]">
                    {detail.graph_edges.slice(0, 10).map((e, i) => (
                      <div key={i} className="rounded bg-white px-2 py-1">
                        {pick(e, "from_id")} <span className="font-bold text-[#0F6CBD]">:{pick(e, "rel")}</span> {pick(e, "to_id")}
                      </div>
                    ))}
                    {graphNodes.length + detail.graph_edges.length === 0 && <div className="text-[12px] text-slate-400">ยังไม่มีข้อมูล</div>}
                  </div>
                </Section>

                {(detail.evidence_quotes.length > 0 || detail.obsidian_note) && (
                  <Section title="หลักฐานอ้างอิง (Evidence)" count={detail.evidence_quotes.length}>
                    <div className="space-y-1.5 text-[12px]">
                      {detail.evidence_quotes.slice(0, 8).map((q, i) => (
                        <blockquote key={i} className="border-l-2 border-[#0F6CBD] bg-white pl-2 text-slate-700">
                          {pick(q, "quote", "text")}
                          <span className="ml-1 font-mono text-[10px] text-slate-400">{pick(q, "evidence_id", "id")}</span>
                        </blockquote>
                      ))}
                      {detail.obsidian_note && <div className="font-mono text-[11px] text-slate-500">Obsidian: {pick(detail.obsidian_note, "path", "rel_path", "filename")}</div>}
                    </div>
                  </Section>
                )}

                {detail.jobs.length > 0 && (
                  <Section title="ประวัติงานอัตโนมัติ (Job runs)" count={detail.jobs.length}>
                    <div className="space-y-1 text-[12px]">
                      {detail.jobs.map((j, i) => (
                        <div key={i} className="flex items-center justify-between gap-2 rounded bg-white px-2 py-1">
                          <span className="font-mono">{pick(j, "job_id")}</span>
                          <span className="text-slate-500">Step {pick(j, "step")}</span>
                          <StatusPill tone={toneForStatus(pick(j, "state"))}>{pick(j, "state")}</StatusPill>
                        </div>
                      ))}
                    </div>
                  </Section>
                )}
              </div>
            </details>
          </>
        )}
      </div>
    </SlideOverDrawer>
  );
};

/** Small button that opens the global Raw Input & Traceability drawer (convenience wrapper). */
export const InspectLineageButton: React.FC<{ kind: AssetKind; id: string; label?: string; className?: string; testId?: string }> = ({
  kind,
  id,
  label = "ดูข้อมูลดิบและที่มา",
  className,
  testId,
}) => {
  const { openLineage } = useStudio();
  return (
    <button
      type="button"
      data-testid={testId}
      onClick={(e) => {
        e.stopPropagation();
        openLineage(kind, id);
      }}
      className={cx("f-btn f-btn-sm", className)}
    >
      <FileSearch className="h-3 w-3" /> {label}
    </button>
  );
};
