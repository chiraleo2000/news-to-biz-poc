import React, { useEffect, useState } from "react";
import { AuthUser, apiFetch } from "../api";

interface LinkItem {
  name: string;
  url: string;
  category?: string;
}

interface Pipeline {
  id: string;
  label: string;
  conn_id: string;
  type: string;
  bucket: string;
  catalog: LinkItem[];
  active: LinkItem[];
  hub_url: string;
}

interface SourceRequest {
  request_id: string;
  title: string;
  url: string | null;
  status: string;
  requested_by: string;
}

export const CatalogPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [pipes, setPipes] = useState<Pipeline[]>([]);
  const [pipeId, setPipeId] = useState("gov");
  const [requests, setRequests] = useState<SourceRequest[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    const catalog = await apiFetch<{ pipelines: Pipeline[] }>("/v1/source-catalog", actor);
    setPipes(catalog.pipelines);
    try {
      const reqs = await apiFetch<SourceRequest[]>("/v1/source-requests", actor);
      setRequests(reqs);
    } catch {
      setRequests([]);
    }
  };

  useEffect(() => {
    void load().catch((e: unknown) => setError(e instanceof Error ? e.message : "โหลดไม่สำเร็จ"));
  }, [actor]);

  const current = pipes.find((p) => p.id === pipeId) ?? pipes[0];
  const canRequest = actor.role === "admin" || actor.role === "user";
  const isAdmin = actor.role === "admin";

  const connFor = (url: string | null) => {
    if (!url) return "CONN-GOV";
    const found = pipes.find(
      (p) => p.hub_url === url || p.active.some((a) => a.url === url) || p.catalog.some((c) => c.url === url)
    );
    return found?.conn_id ?? "CONN-GOV";
  };

  const requestItem = async (pipe: Pipeline, item: LinkItem) => {
    setError(null);
    setNotice(null);
    try {
      await apiFetch("/v1/source-requests", actor, {
        method: "POST",
        body: JSON.stringify({
          title: item.name,
          url: item.url,
          type: pipe.type,
          bucket: pipe.bucket,
          reason: `ขอติดตามเว็บนี้ในสาย${pipe.label}`,
        }),
      });
      setNotice(`ส่งคำขอติดตาม “${item.name}” แล้ว`);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "ส่งคำขอไม่สำเร็จ");
    }
  };

  const decide = async (req: SourceRequest, decision: "approve" | "reject") => {
    setError(null);
    await apiFetch(`/v1/source-requests/${req.request_id}/decision`, actor, {
      method: "POST",
      body: JSON.stringify({ decision, conn_id: connFor(req.url) }),
    });
    await load();
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-[20px] font-semibold text-slate-900">เพิ่มแหล่ง</h2>
        <p className="text-sm text-slate-500">เลือกเว็บที่ยังไม่ได้เปิดติดตาม แล้วขอให้ผู้ดูแลเปิดใช้</p>
      </div>
      {!isAdmin && (
        <div data-testid="non-admin-notice" className="rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-900">
          คุณขอเปิดใช้ได้ ผู้ดูแลจะเป็นคนอนุมัติ
        </div>
      )}
      {notice && <div className="rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div>}
      {error && <div className="rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}

      <div className="flex flex-wrap gap-2">
        {pipes.map((p) => (
          <button
            key={p.id}
            type="button"
            onClick={() => setPipeId(p.id)}
            className={`rounded-full px-4 py-2 text-sm ${current?.id === p.id ? "bg-[#0F6CBD] text-white" : "bg-white ring-1 ring-slate-200"}`}
          >
            {p.label}
          </button>
        ))}
      </div>

      {current && (
        <div className="grid gap-3 md:grid-cols-2">
          {current.catalog.map((item) => (
            <div key={item.url} className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="text-xs text-slate-500">{item.category}</div>
              <div className="font-medium">{item.name}</div>
              <div className="truncate text-sm text-slate-500">{item.url}</div>
              <button
                type="button"
                data-testid="submit-ticket-btn"
                disabled={!canRequest}
                onClick={() => void requestItem(current, item)}
                className="mt-3 rounded-lg bg-[#0F6CBD] px-3 py-1.5 text-sm text-white disabled:opacity-40"
              >
                ขอติดตามเว็บนี้
              </button>
            </div>
          ))}
        </div>
      )}

      <div data-testid="source-requests-list" className="rounded-xl border border-slate-200 bg-white p-4">
        <h3 className="mb-3 font-semibold">คำขอที่ส่งแล้ว</h3>
        <div className="space-y-2">
          {requests.map((r) => (
            <div key={r.request_id} data-testid={`ticket-row-${r.request_id}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-sm">
              <div>
                <div className="font-medium">{r.title}</div>
                <div className="text-slate-500">{r.status === "pending" ? "รอเปิดใช้" : r.status === "approved" ? "เปิดใช้แล้ว" : r.status}</div>
              </div>
              {isAdmin && r.status === "pending" && (
                <button
                  type="button"
                  data-testid={`approve-ticket-${r.request_id}`}
                  onClick={() => void decide(r, "approve")}
                  className="rounded-lg bg-[#107C41] px-3 py-1.5 text-white"
                >
                  เปิดใช้
                </button>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
