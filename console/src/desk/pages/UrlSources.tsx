import React, { useCallback, useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import { AuthUser, apiFetch } from "../../api";
import { Card, Empty, ErrorNote, Loading, Page } from "../ui";

interface SourceRequest {
  request_id: string;
  title: string;
  url: string | null;
  reason?: string | null;
  status: string;
  requested_by: string;
}

const STATUS_META: Record<string, { text: string; tone: string }> = {
  pending: { text: "รอผู้ดูแลเปิดใช้", tone: "bg-amber-50 text-amber-800 border-amber-200" },
  approved: { text: "เปิดใช้แล้ว", tone: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  rejected: { text: "ไม่เปิดใช้", tone: "bg-rose-50 text-rose-800 border-rose-200" },
};

export const UrlSourcesPage: React.FC<{ user: AuthUser; onToast: (t: string) => void }> = ({ user, onToast }) => {
  const [rows, setRows] = useState<SourceRequest[] | null>(null);
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(() => {
    apiFetch<SourceRequest[]>("/v1/source-requests", user)
      .then((list) => setRows(list.filter((row) => user.role === "admin" || row.requested_by === user.email || row.requested_by === user.user_id)))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "โหลดคำขอไม่ได้"));
  }, [user]);
  useEffect(load, [load]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setError(null);
    const name = title.trim();
    const link = url.trim();
    const why = reason.trim();
    if (!name) {
      setError("ใส่ชื่อแหล่งข้อมูล");
      return;
    }
    let parsed: URL;
    try {
      parsed = new URL(link);
    } catch {
      setError("วางลิงก์ที่ขึ้นต้นด้วย https://");
      return;
    }
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
      setError("ลิงก์ต้องขึ้นต้นด้วย https://");
      return;
    }
    if (!why) {
      setError("บอกสั้น ๆ ว่าทำไมต้องติดตามแหล่งนี้");
      return;
    }
    setBusy(true);
    try {
      await apiFetch("/v1/source-requests", user, {
        method: "POST",
        body: JSON.stringify({ title: name, url: link, type: "news", bucket: "news", reason: why }),
      });
      onToast("ส่งคำขอแล้ว รอผู้ดูแลเปิดใช้");
      setTitle("");
      setUrl("");
      setReason("");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "ส่งคำขอไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  const decide = async (requestId: string, decision: "approve" | "reject") => {
    if (busyId) return;
    setBusyId(requestId);
    setError(null);
    try {
      await apiFetch(`/v1/source-requests/${requestId}/decision`, user, {
        method: "POST",
        body: JSON.stringify({ decision }),
      });
      onToast(decision === "approve" ? "เปิดใช้แหล่งนี้แล้ว" : "ปฏิเสธคำขอแหล่งนี้แล้ว");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "บันทึกผลไม่สำเร็จ");
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (requestId: string) => {
    if (busyId) return;
    setBusyId(requestId);
    setError(null);
    try {
      await apiFetch(`/v1/source-requests/${requestId}`, user, { method: "DELETE" });
      onToast("ลบคำขอแหล่งแล้ว");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "ลบคำขอไม่สำเร็จ");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <Page
      title="แหล่งจากลิงก์"
      hint="ใส่เว็บที่ต้องการติดตาม ผู้ดูแลจะเปิดใช้ให้ ระหว่างรอ สามารถเพิ่มข่าวทีละลิงก์ได้ที่เมนูเพิ่มข่าวหรือเอกสาร"
    >
      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="p-5 lg:col-span-2">
          <h2 className="text-[16px] font-semibold text-slate-900">ขอเพิ่มแหล่ง</h2>
          <p className="mt-1 text-[13px] text-slate-500">หลังส่งคำขอ แหล่งจะยังไม่ดึงข่าวเองจนกว่าผู้ดูแลจะอนุมัติ</p>
          <form className="mt-3 space-y-3" onSubmit={(e) => void submit(e)} data-testid="url-source-form">
            <label className="block text-[13px] text-slate-700">
              <span>ชื่อแหล่ง</span>
              <input className="f-input mt-1" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="เช่น เว็บประกาศหน่วยงาน" required />
            </label>
            <label className="block text-[13px] text-slate-700">
              <span>ลิงก์</span>
              <input className="f-input mt-1" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://" required />
            </label>
            <label className="block text-[13px] text-slate-700">
              <span>เหตุผลที่ต้องติดตาม</span>
              <textarea className="f-input mt-1" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="เช่น ใช้ติดตามประกาศจัดซื้อที่เกี่ยวข้องกับงานของทีม" required />
            </label>
            <ErrorNote text={error} />
            <button type="submit" className="f-btn-primary w-full justify-center" data-testid="url-source-submit" disabled={busy}>{busy ? "กำลังส่ง…" : "ส่งคำขอแหล่งนี้"}</button>
          </form>
        </Card>
        <div className="lg:col-span-3">
          {!rows && <Loading />}
          {rows?.length === 0 && <Empty title="ยังไม่มีคำขอแหล่งจากลิงก์" hint="กรอกชื่อและลิงก์ด้านซ้าย แล้วกดส่งคำขอ" />}
          {!!rows?.length && (
            <Card>
              {rows.map((row) => {
                const badge = STATUS_META[row.status] || { text: row.status, tone: "bg-slate-100 text-slate-700 border-slate-300" };
                const isOwner = row.requested_by === user.email || row.requested_by === user.user_id;
                const canDelete = user.role === "admin" || isOwner;
                return (
                  <div key={row.request_id} className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-4 py-3 last:border-b-0" data-testid={`url-request-${row.request_id}`}>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-[14px] font-medium text-slate-900">{row.title}</span>
                        <span className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.tone}`}>{badge.text}</span>
                      </div>
                      {row.url && <div className="truncate text-[13px] text-[#0F6CBD]">{row.url}</div>}
                      {row.reason && <div className="mt-1 text-[13px] text-slate-600">{row.reason}</div>}
                      {user.role === "admin" && <div className="mt-1 text-[12px] text-slate-400">ผู้ขอ: {row.requested_by}</div>}
                    </div>
                    <div className="flex shrink-0 flex-wrap items-center gap-2">
                      {user.role === "admin" && row.status === "pending" && (
                        <>
                          <button type="button" className="f-btn-primary" disabled={busyId === row.request_id} data-testid={`url-approve-${row.request_id}`} onClick={() => void decide(row.request_id, "approve")}>เปิดใช้</button>
                          <button type="button" className="f-btn" disabled={busyId === row.request_id} data-testid={`url-reject-${row.request_id}`} onClick={() => void decide(row.request_id, "reject")}>ไม่เปิดใช้</button>
                        </>
                      )}
                      {canDelete && (
                        <button type="button" className="f-btn text-rose-700" disabled={busyId === row.request_id} data-testid={`url-delete-${row.request_id}`} aria-label={`ลบคำขอ ${row.title}`} onClick={() => void remove(row.request_id)}>
                          <Trash2 className="h-3.5 w-3.5" /> ลบ
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </Card>
          )}
        </div>
      </div>
    </Page>
  );
};
