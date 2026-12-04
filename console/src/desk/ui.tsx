import React, { useEffect, useLayoutEffect, useRef } from "react";
import { Loader2, X } from "lucide-react";
import { GROUP_TONE, NewsCard, REVIEW_WORDS, ReviewState, SOURCE_TONE, thaiDate } from "./api";

export const Page: React.FC<{ title: string; hint?: string; actions?: React.ReactNode; children: React.ReactNode }> = ({
  title,
  hint,
  actions,
  children,
}) => (
  <div className="mx-auto w-full max-w-6xl px-6 py-6">
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-[22px] font-semibold text-slate-900">{title}</h1>
        {hint && <p className="mt-1 text-[14px] text-slate-500">{hint}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
    {children}
  </div>
);

export const Card: React.FC<{ className?: string; children: React.ReactNode }> = ({ className = "", children }) => (
  <div className={`rounded-xl border border-slate-200 bg-white ${className}`}>{children}</div>
);

export const Stat: React.FC<{ label: string; value: React.ReactNode; note?: string; onClick?: () => void }> = ({
  label,
  value,
  note,
  onClick,
}) => (
  <button
    type="button"
    onClick={onClick}
    disabled={!onClick}
    className="rounded-xl border border-slate-200 bg-white p-4 text-left enabled:hover:border-[#0F6CBD] disabled:cursor-default"
  >
    <div className="text-[13px] text-slate-500">{label}</div>
    <div className="mt-1 text-[26px] font-semibold text-slate-900 tnum">{value}</div>
    {note && <div className="mt-0.5 text-[12px] text-slate-500">{note}</div>}
  </button>
);

export const SourceBadge: React.FC<{ sourceKey: string; label: string }> = ({ sourceKey, label }) => (
  <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[12px] font-medium ${SOURCE_TONE[sourceKey] || SOURCE_TONE.manual}`}>
    {label}
  </span>
);

export const GroupBadge: React.FC<{ name?: string | null; color?: string | null }> = ({ name, color }) => {
  if (!name) return null;
  const tone = GROUP_TONE[color || "slate"] || GROUP_TONE.slate;
  return <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${tone}`}>{name}</span>;
};

export const ReviewBadge: React.FC<{ state: ReviewState }> = ({ state }) => {
  const word = REVIEW_WORDS[state];
  if (!word) return null;
  const tone: Record<string, string> = {
    waiting: "bg-amber-50 text-amber-800 border-amber-200",
    confirmed: "bg-emerald-50 text-emerald-800 border-emerald-200",
    corrected: "bg-sky-50 text-sky-800 border-sky-200",
    rejected: "bg-slate-100 text-slate-600 border-slate-300",
  };
  return <span className={`inline-flex rounded-full border px-2 py-0.5 text-[12px] ${tone[state]}`}>{word}</span>;
};

export const Tag: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <span className="inline-flex rounded-md bg-slate-100 px-1.5 py-0.5 text-[12px] text-slate-600">{children}</span>
);

export const Loading: React.FC<{ text?: string }> = ({ text = "กำลังโหลด…" }) => (
  <div className="flex items-center gap-2 py-10 text-[14px] text-slate-500">
    <Loader2 className="h-4 w-4 animate-spin" /> {text}
  </div>
);

export const Empty: React.FC<{ title: string; hint?: string; action?: React.ReactNode }> = ({ title, hint, action }) => (
  <div className="rounded-xl border border-dashed border-slate-300 bg-white px-6 py-10 text-center">
    <div className="text-[15px] font-medium text-slate-800">{title}</div>
    {hint && <div className="mt-1 text-[13px] text-slate-500">{hint}</div>}
    {action && <div className="mt-4">{action}</div>}
  </div>
);

export const ErrorNote: React.FC<{ text: string | null }> = ({ text }) =>
  text ? <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[13px] text-rose-800">{text}</div> : null;

export const Toast: React.FC<{ text: string | null; onDone: () => void }> = ({ text, onDone }) => {
  useEffect(() => {
    if (!text) return;
    const t = setTimeout(onDone, 3200);
    return () => clearTimeout(t);
  }, [text, onDone]);
  if (!text) return null;
  return (
    <div className="fixed bottom-6 left-1/2 z-50 -translate-x-1/2 rounded-lg bg-slate-900 px-4 py-2.5 text-[14px] text-white shadow-lg">
      {text}
    </div>
  );
};

export const Drawer: React.FC<{ open: boolean; onClose: () => void; children: React.ReactNode }> = ({ open, onClose, children }) => {
  const ref = useRef<HTMLDialogElement>(null);
  const onCloseRef = useRef(onClose);
  const openRef = useRef(open);
  const closingByProp = useRef(false);
  onCloseRef.current = onClose;
  openRef.current = open;

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const handleClose = () => {
      if (!closingByProp.current && openRef.current) onCloseRef.current();
    };
    // Escape closes a modal dialog natively and fires "close"; a click on the dimmed backdrop lands on the dialog itself.
    const handleBackdropClick = (event: MouseEvent) => {
      if (event.target === el && openRef.current) onCloseRef.current();
    };
    el.addEventListener("close", handleClose);
    el.addEventListener("click", handleBackdropClick);
    return () => {
      el.removeEventListener("close", handleClose);
      el.removeEventListener("click", handleBackdropClick);
      if (el.open) el.close();
    };
  }, []);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open) {
      if (!el.open) el.showModal();
    } else if (el.open) {
      closingByProp.current = true;
      el.close();
      closingByProp.current = false;
    }
  }, [open]);

  return (
    <dialog ref={ref} className="desk-drawer" aria-label="รายละเอียด" aria-modal="true">
      <div className="relative h-full w-full max-w-2xl overflow-y-auto bg-white shadow-drawer">
        <button type="button" onClick={onClose} className="absolute right-4 top-4 rounded-md p-1.5 text-slate-500 hover:bg-slate-100" aria-label="ปิด">
          <X className="h-5 w-5" />
        </button>
        {children}
      </div>
    </dialog>
  );
};

export const NewsRow: React.FC<{ item: NewsCard; onOpen: () => void; right?: React.ReactNode }> = ({ item, onOpen, right }) => (
  <div className="flex gap-3 border-b border-slate-100 px-4 py-3.5 last:border-b-0 hover:bg-slate-50">
    <button type="button" onClick={onOpen} className="min-w-0 flex-1 text-left">
      <div className="mb-1 flex flex-wrap items-center gap-2 text-[12px] text-slate-500">
        <SourceBadge sourceKey={item.source_key} label={item.source_label} />
        {item.group_name && <GroupBadge name={item.group_name} color={item.group_color} />}
        {item.importance === "high" && <span className="rounded-full bg-rose-600 px-2 py-0.5 text-[11px] font-medium text-white">สำคัญ</span>}
        <span>{thaiDate(item.published_at)}</span>
        {(item.agency || item.publisher) && <span>• {item.agency || item.publisher}</span>}
        <ReviewBadge state={item.review_status} />
      </div>
      <div className="text-[15px] font-medium leading-snug text-slate-900">{item.title}</div>
      <div className="mt-1 line-clamp-2 text-[13px] leading-relaxed text-slate-600">{item.summary}</div>
    </button>
    {right && <div className="flex shrink-0 items-start">{right}</div>}
  </div>
);
