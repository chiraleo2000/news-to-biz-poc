import React, { useCallback, useEffect, useState } from "react";
import { Cable, Play } from "lucide-react";
import { AuthUser, ConnectionRow, apiFetch, fetchConnections, patchConnection } from "../api";
import { CatalogPage } from "./CatalogPage";
import { SourcesPage } from "./SourcesPage";
import { UploadPage } from "./UploadPage";
import { AutoPill, Notice, OriginBadge, OwnerBadge, PageHeader, SourceUrlLink, StatusPill, cx, toneForStatus, useOwnerOptions } from "../components/FoundryUI";
import { CONNECTION_TYPE_TH, statusTh } from "../constants";
import { useStudio } from "../components/StudioContext";

export type ConnectorTab = "connections" | "sources" | "catalog" | "upload";

const TABS: Array<{ id: ConnectorTab; label: string }> = [
  { id: "connections", label: "การเชื่อมต่อ" },
  { id: "sources", label: "แหล่งที่เปิดใช้" },
  { id: "catalog", label: "ขอเพิ่มแหล่ง" },
  { id: "upload", label: "ส่งเอกสาร" },
];

export const ConnectorsPage: React.FC<{ actor: AuthUser; initialTab?: ConnectorTab }> = ({ actor, initialTab = "connections" }) => {
  const { openOwner, setCrumb } = useStudio();
  const [tab, setTab] = useState<ConnectorTab>(initialTab);
  const [rows, setRows] = useState<ConnectionRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [freshKey, setFreshKey] = useState<string | null>(null);
  const [ownerVersion, setOwnerVersion] = useState(0);
  const owners = useOwnerOptions(actor, ownerVersion);
  const isAdmin = actor.role === "admin";

  const load = useCallback(async () => {
    try {
      setRows(await fetchConnections(actor));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดการเชื่อมต่อไม่สำเร็จ");
    }
  }, [actor]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    setCrumb(TABS.find((t) => t.id === tab)?.label ?? null);
    return () => setCrumb(null);
  }, [tab, setCrumb]);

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

  const reassign = async (connId: string, ownerId: string | null) => {
    setError(null);
    try {
      await patchConnection(actor, connId, { owner_id: ownerId });
      setOwnerVersion((v) => v + 1);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "เปลี่ยนเจ้าของไม่สำเร็จ");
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

  return (
    <div className="space-y-4">
      <PageHeader
        icon={<Cable className="h-5 w-5" />}
        title="แหล่งข้อมูลและการเชื่อมต่อ"
        subtitle="ช่องทางนำข้อมูลเข้าทั้งหมดอยู่ที่นี่ · ระบบดึงและรับข้อมูลให้เองอัตโนมัติ ผู้ดูแลแค่ตรวจว่าแหล่งไหนเชื่อมอยู่และใครเป็นเจ้าของ"
        actions={<AutoPill>ระบบรับข้อมูลอัตโนมัติ</AutoPill>}
      />
      <div className="flex flex-wrap gap-1 border-b border-line">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            data-testid={`connector-tab-${item.id}`}
            onClick={() => setTab(item.id)}
            className={cx("f-tab", tab === item.id && "f-tab-active")}
          >
            {item.label}
          </button>
        ))}
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {freshKey && <Notice tone="warning">คีย์แสดงครั้งเดียว: <span className="font-mono">{freshKey}</span></Notice>}
      {tab === "connections" && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-slate-500">
            <span>สถานะด้านล่างตรวจให้อัตโนมัติ — ปุ่มในคอลัมน์ขวา “ทำเองเมื่อจำเป็น” ใช้เฉพาะตอนต้องแก้ปัญหา</span>
            <button type="button" disabled={!isAdmin} onClick={() => void runCollector()} className="f-btn f-btn-sm">
              <Play className="h-3 w-3" /> รันตัวดึง RSS ตอนนี้ (Manual)
            </button>
          </div>
          <div className="f-card overflow-x-auto" data-testid="connections-list">
            <table className="min-w-full text-left">
              <thead>
                <tr>
                  <th className="f-th">ชื่อการเชื่อมต่อ</th>
                  <th className="f-th">ประเภทข้อมูล</th>
                  <th className="f-th">ชนิด</th>
                  <th className="f-th">เจ้าของข้อมูล</th>
                  <th className="f-th">สถานะ</th>
                  <th className="f-th">ลิงก์ / ปลายทาง</th>
                  <th className="f-th text-right">ทำเองเมื่อจำเป็น</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((row) => (
                  <tr key={row.conn_id} data-testid={`conn-${row.conn_id}`} className="hover:bg-[#FAFBFD]">
                    <td className="f-td">
                      <div className="font-medium">{row.name}</div>
                      <div className="font-mono text-[11px] text-slate-500">{row.conn_id}</div>
                    </td>
                    <td className="f-td"><OriginBadge origin={row.data_origin || "online"} /></td>
                    <td className="f-td text-[12px]" title={`${row.type}/${row.provider}`}>{CONNECTION_TYPE_TH[row.type] ?? row.type}</td>
                    <td className="f-td">
                      <OwnerBadge
                        ownerId={row.owner_id}
                        ownerName={row.owner_name}
                        canEdit={isAdmin}
                        owners={owners}
                        onOpen={openOwner}
                        onReassign={(id) => reassign(row.conn_id, id)}
                      />
                    </td>
                    <td className="f-td"><StatusPill tone={toneForStatus(row.status)}>{statusTh(row.status)}</StatusPill></td>
                    <td className="f-td max-w-xs text-[12px]">
                      {row.endpoint ? (
                        row.endpoint.startsWith("http") ? <SourceUrlLink url={row.endpoint} kind="original" /> : <span className="block truncate font-mono">{row.endpoint}</span>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    <td className="f-td">
                      {isAdmin && (
                        <div className="flex justify-end gap-1 opacity-80 hover:opacity-100">
                          <button type="button" className="f-btn f-btn-sm" onClick={() => void act(row.conn_id, "test")}>ทดสอบ</button>
                          <button type="button" className="f-btn f-btn-sm" onClick={() => void act(row.conn_id, "activate")}>เปิดใช้</button>
                          {["agent", "mcp", "webhook", "api"].includes(row.type) && (
                            <button type="button" className="f-btn f-btn-sm" onClick={() => void act(row.conn_id, "rotate-key")}>หมุนคีย์</button>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-slate-500">สำหรับนักพัฒนา: ปลายทาง MCP http://127.0.0.1:8101/mcp — ดู docs/MCP_CONNECTOR.md</p>
        </div>
      )}
      {tab === "sources" && <SourcesPage actor={actor} />}
      {tab === "catalog" && <CatalogPage actor={actor} />}
      {tab === "upload" && <UploadPage actor={actor} />}
    </div>
  );
};
