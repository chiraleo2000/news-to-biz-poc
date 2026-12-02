import React, { useEffect, useState } from "react";
import { AuthUser, apiFetch } from "../api";
import { CatalogPage } from "./CatalogPage";
import { SourcesPage } from "./SourcesPage";
import { UploadPage } from "./UploadPage";

export type ConnectorTab = "connections" | "sources" | "catalog" | "upload";

interface ConnectionRow {
  conn_id: string;
  name: string;
  type: string;
  provider: string;
  endpoint: string | null;
  status: string;
  daily_quota: number;
  api_key_once?: string | null;
}

export const ConnectorsPage: React.FC<{ actor: AuthUser; initialTab?: ConnectorTab }> = ({ actor, initialTab = "connections" }) => {
  const [tab, setTab] = useState<ConnectorTab>(initialTab);
  const [rows, setRows] = useState<ConnectionRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [freshKey, setFreshKey] = useState<string | null>(null);
  const isAdmin = actor.role === "admin";

  const load = async () => {
    try {
      setRows(await apiFetch<ConnectionRow[]>("/v1/connections", actor));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดการเชื่อมต่อไม่สำเร็จ");
    }
  };

  useEffect(() => {
    void load();
  }, [actor]);

  const act = async (connId: string, action: "test" | "activate" | "rotate-key") => {
    setError(null);
    setFreshKey(null);
    try {
      const res = await apiFetch<ConnectionRow>(`/v1/connections/${connId}/${action}`, actor, { method: "POST" });
      if (res.api_key_once) setFreshKey(`${connId}: ${res.api_key_once}`);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "ทำรายการไม่สำเร็จ");
    }
  };

  const runCollector = async () => {
    setError(null);
    try {
      await apiFetch("/v1/collector/run", actor, { method: "POST", body: JSON.stringify({ source_id: "SRC-RSS-01" }) });
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "สั่งรันตัวดึงไม่สำเร็จ");
    }
  };

  const tabs: Array<{ id: ConnectorTab; label: string }> = [
    { id: "connections", label: "การเชื่อมต่อ" },
    { id: "sources", label: "แหล่งที่เปิดใช้" },
    { id: "catalog", label: "ขอเพิ่มแหล่ง" },
    { id: "upload", label: "ส่งเอกสาร" },
  ];

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-2xl font-bold">การเชื่อมต่อ</h2>
        <p className="text-sm text-slate-500">ช่องทาง A อัปโหลด, B โค้ดดึง, C MCP, D ค้นเว็บโอเพนซอร์ส</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {tabs.map((item) => (
          <button
            key={item.id}
            type="button"
            data-testid={`connector-tab-${item.id}`}
            onClick={() => setTab(item.id)}
            className={`rounded-lg px-3 py-1.5 text-sm ${tab === item.id ? "bg-slate-900 text-white" : "border border-slate-200 bg-white"}`}
          >
            {item.label}
          </button>
        ))}
      </div>
      {error && <div className="rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}
      {freshKey && <div className="rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-950">คีย์แสดงครั้งเดียว: {freshKey}</div>}
      {tab === "connections" && (
        <div className="space-y-3">
          <div className="flex justify-end">
            <button type="button" disabled={!isAdmin} onClick={() => void runCollector()} className="rounded-lg bg-blue-600 px-3 py-2 text-sm text-white disabled:opacity-50">
              รันตัวดึง RSS ตอนนี้
            </button>
          </div>
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white" data-testid="connections-list">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-3 py-2">ชื่อ</th>
                  <th className="px-3 py-2">ชนิด</th>
                  <th className="px-3 py-2">สถานะ</th>
                  <th className="px-3 py-2">ปลายทาง</th>
                  <th className="px-3 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.conn_id} className="border-t border-slate-100" data-testid={`conn-${row.conn_id}`}>
                    <td className="px-3 py-2">
                      <div className="font-medium">{row.name}</div>
                      <div className="text-xs text-slate-500">{row.conn_id}</div>
                    </td>
                    <td className="px-3 py-2">{row.type}/{row.provider}</td>
                    <td className="px-3 py-2">{row.status}</td>
                    <td className="max-w-xs truncate px-3 py-2 text-xs">{row.endpoint}</td>
                    <td className="px-3 py-2">
                      {isAdmin && (
                        <div className="flex gap-1">
                          <button type="button" className="rounded border px-2 py-1 text-xs" onClick={() => void act(row.conn_id, "test")}>ทดสอบ</button>
                          <button type="button" className="rounded border px-2 py-1 text-xs" onClick={() => void act(row.conn_id, "activate")}>เปิดใช้</button>
                          {["agent", "mcp", "webhook", "api"].includes(row.type) && (
                            <button type="button" className="rounded border px-2 py-1 text-xs" onClick={() => void act(row.conn_id, "rotate-key")}>หมุนคีย์</button>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-slate-500">MCP: http://127.0.0.1:8101/mcp — ดู docs/MCP_CONNECTOR.md</p>
        </div>
      )}
      {tab === "sources" && <SourcesPage actor={actor} />}
      {tab === "catalog" && <CatalogPage actor={actor} />}
      {tab === "upload" && <UploadPage actor={actor} />}
    </div>
  );
};
