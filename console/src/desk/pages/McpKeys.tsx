import React, { useCallback, useEffect, useState } from "react";
import { Copy, KeyRound, Plus, ShieldAlert, ShieldCheck } from "lucide-react";
import { AuthUser } from "../../api";
import { McpAuditRow, McpKeyCreated, McpKeysList, attempt, desk, thaiDate } from "../api";
import { Card, Empty, ErrorNote, Loading, Page } from "../ui";

const KEY_STATUS: Record<string, { text: string; tone: string }> = {
  active: { text: "ใช้งานได้", tone: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  revoked: { text: "ถูกยกเลิกแล้ว", tone: "bg-rose-50 text-rose-800 border-rose-200" },
  expired: { text: "หมดอายุแล้ว", tone: "bg-amber-50 text-amber-800 border-amber-200" },
};

const AUDIT_STATUS: Record<string, { text: string; tone: string }> = {
  ok: { text: "สำเร็จ", tone: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  denied: { text: "ถูกปฏิเสธ", tone: "bg-amber-50 text-amber-800 border-amber-200" },
  error: { text: "ขัดข้อง", tone: "bg-rose-50 text-rose-800 border-rose-200" },
};

export const McpKeysPage: React.FC<{ user: AuthUser; onToast: (t: string) => void }> = ({ user, onToast }) => {
  const [data, setData] = useState<McpKeysList | null>(null);
  const [audit, setAudit] = useState<McpAuditRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["rag:read", "raw:read", "records:read", "graph:read"]);
  const [expiresDays, setExpiresDays] = useState<string>("90");
  const [busy, setBusy] = useState(false);
  const [createdKey, setCreatedKey] = useState<McpKeyCreated | null>(null);

  const load = useCallback(() => {
    desk.mcpKeys(user).then(setData).catch((e) => setError(e instanceof Error ? e.message : "โหลดข้อมูลไม่ได้"));
    desk.mcpAudit(user).then(setAudit).catch(() => setAudit([]));
  }, [user]);
  useEffect(load, [load]);

  const copy = async (text: string, msg = "คัดลอกแล้ว") => {
    try {
      await navigator.clipboard.writeText(text);
      onToast(msg);
    } catch {
      onToast("คัดลอกไม่ได้ กรุณาเลือกข้อความแล้วคัดลอกเอง");
    }
  };

  const toggleScope = (sc: string) => {
    setScopes((prev) => (prev.includes(sc) ? prev.filter((x) => x !== sc) : [...prev, sc]));
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      onToast("กรุณาตั้งชื่อกุญแจ");
      return;
    }
    if (scopes.length === 0) {
      onToast("เลือกสิทธิ์อย่างน้อย 1 รายการ");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const created = await desk.createMcpKey(user, {
        name: name.trim(),
        scopes,
        expires_days: expiresDays === "none" ? null : Number(expiresDays),
      });
      setCreatedKey(created);
      setName("");
      onToast("สร้างกุญแจใหม่แล้ว กรุณาคัดลอกเก็บไว้ทันที");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "สร้างกุญแจไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  const handleRevoke = (keyId: string) =>
    attempt(async () => {
      await desk.revokeMcpKey(user, keyId);
      onToast("ยกเลิกกุญแจแล้ว");
      load();
    }, onToast);

  const publicUrl = data?.urls.public_url || "https://ai-pc-dev-poc.ngrok-free.app/mcp";
  const keyPlaceholder = createdKey?.raw_key_once || "<รหัสกุญแจของคุณ>";

  const curlSnippet = String.raw`curl.exe -s -X POST "${publicUrl}" -H "Authorization: Bearer ${keyPlaceholder}" -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"rag_search\",\"arguments\":{\"q\":\"PDPA\",\"k\":5}}}"`;

  const sdkSnippet = `from claude_agent_sdk import ClaudeAgentOptions\nimport os\n\noptions = ClaudeAgentOptions(\n    mcp_servers={\n        "n2b": {\n            "type": "http",\n            "url": "${publicUrl}",\n            "headers": {"Authorization": f"Bearer {os.environ['N2B_MCP_KEY']}"},\n        }\n    },\n    allowed_tools=["mcp__n2b__rag_search", "mcp__n2b__rag_context", "mcp__n2b__evidence_get"],\n)`;

  return (
    <Page
      title="กุญแจเชื่อมต่อระบบ"
      hint="ออกรหัสผ่านแบบอ่านอย่างเดียวให้แอปภายนอกหรือผู้ช่วยอัจฉริยะเข้ามาค้นข่าวและข้อมูลได้ โดยบันทึกประวัติการใช้งานทุกครั้ง"
    >
      <ErrorNote text={error} />
      {!data && !error && <Loading />}

      {data && (
        <div className="space-y-6">
          <Card className="p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-[16px] font-semibold text-slate-900">ที่อยู่สำหรับเชื่อมต่อ</h2>
                <p className="mt-0.5 text-[13px] text-slate-600">
                  เปิดให้อ่านอย่างเดียว จำกัดความถี่ {data.rate_limit_per_min} ครั้งต่อนาที ปกปิดข้อมูลส่วนบุคคลอัตโนมัติ
                </p>
              </div>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-[12px] font-medium text-emerald-800">
                <ShieldCheck className="h-4 w-4" /> อ่านอย่างเดียว
              </span>
            </div>
            <div className="mt-4 grid gap-3 md:grid-cols-3">
              {[
                { label: "ที่อยู่สาธารณะ (HTTPS)", val: data.urls.public_url },
                { label: "ที่อยู่ในเครื่อง (HTTPS)", val: data.urls.local_https_url },
                { label: "ที่อยู่ในเครื่อง (HTTP)", val: data.urls.local_url },
              ].map((u) => (
                <div key={u.label} className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <div className="text-[12px] text-slate-500">{u.label}</div>
                  <div className="mt-1 flex items-center justify-between gap-2">
                    <code className="truncate text-[12px] text-slate-900">{u.val}</code>
                    <button type="button" className="f-btn shrink-0 !px-2 !py-1 text-[12px]" onClick={() => void copy(u.val)}>
                      <Copy className="h-3.5 w-3.5" /> คัดลอก
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </Card>

          {createdKey && (
            <div data-testid="mcp-created-key-banner">
              <Card className="border-amber-300 bg-amber-50 p-5">
                <div className="flex items-start gap-3">
                  <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" />
                  <div className="min-w-0 flex-1">
                    <div className="text-[15px] font-semibold text-amber-950">
                      สร้างกุญแจ “{createdKey.name}” สำเร็จ — แสดงรหัสนี้เพียงครั้งเดียว กรุณาคัดลอกเก็บไว้ทันที
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-2 rounded-lg border border-amber-200 bg-white px-3 py-2">
                      <code className="break-all font-mono text-[13px] font-semibold text-slate-900" data-testid="mcp-raw-key-once">
                        {createdKey.raw_key_once}
                      </code>
                      <button
                        type="button"
                        className="f-btn-primary ml-auto !px-3 !py-1 text-[13px]"
                        onClick={() => void copy(createdKey.raw_key_once, "คัดลอกรหัสกุญแจแล้ว")}
                      >
                        <Copy className="h-3.5 w-3.5" /> คัดลอกรหัส
                      </button>
                    </div>
                  </div>
                </div>
              </Card>
            </div>
          )}

          <Card className="p-5">
            <h2 className="text-[16px] font-semibold text-slate-900">สร้างกุญแจใหม่</h2>
            <form className="mt-4 space-y-4" onSubmit={(e) => void handleCreate(e)}>
              <div className="grid gap-4 md:grid-cols-3">
                <label className="block md:col-span-2">
                  <span className="text-[13px] font-medium text-slate-700">ชื่อกุญแจ</span>
                  <input
                    className="f-input mt-1"
                    placeholder="เช่น แอปสรุปโอกาสทางธุรกิจ"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    data-testid="mcp-key-name-input"
                  />
                </label>
                <label className="block">
                  <span className="text-[13px] font-medium text-slate-700">อายุการใช้งาน</span>
                  <select className="f-select mt-1 w-full" value={expiresDays} onChange={(e) => setExpiresDays(e.target.value)}>
                    <option value="30">30 วัน</option>
                    <option value="90">90 วัน</option>
                    <option value="365">365 วัน</option>
                    <option value="none">ไม่กำหนดวันหมดอายุ</option>
                  </select>
                </label>
              </div>
              <div>
                <div className="mb-2 text-[13px] font-medium text-slate-700">สิทธิ์ที่อนุญาต</div>
                <div className="grid gap-2 md:grid-cols-2">
                  {data.scopes.map((s) => (
                    <label key={s.scope} className="flex cursor-pointer items-start gap-2.5 rounded-lg border border-slate-200 p-3 hover:bg-slate-50">
                      <input
                        type="checkbox"
                        className="mt-0.5"
                        checked={scopes.includes(s.scope)}
                        onChange={() => toggleScope(s.scope)}
                      />
                      <span className="text-[13px]">
                        <span className="font-medium text-slate-900">{s.label}</span>{" "}
                        <span className="font-mono text-[12px] text-slate-500">({s.scope})</span>
                        <span className="block text-[12px] text-slate-500">{s.detail}</span>
                      </span>
                    </label>
                  ))}
                </div>
              </div>
              <div className="flex justify-end">
                <button type="submit" className="f-btn-primary" disabled={busy} data-testid="mcp-create-key-btn">
                  <Plus className="h-4 w-4" /> {busy ? "กำลังสร้าง…" : "สร้างกุญแจใหม่"}
                </button>
              </div>
            </form>
          </Card>

          <div>
            <h2 className="mb-2 text-[16px] font-semibold text-slate-900">รายการกุญแจทั้งหมด</h2>
            {data.keys.length === 0 ? (
              <Empty title="ยังไม่มีกุญแจเชื่อมต่อ" hint="กดปุ่มสร้างกุญแจใหม่ด้านบนเพื่อให้แอปอื่นเริ่มค้นข้อมูล" />
            ) : (
              <Card>
                {data.keys.map((k) => {
                  const st = KEY_STATUS[k.status] || KEY_STATUS.active;
                  return (
                    <div
                      key={k.key_id}
                      data-testid={`mcp-key-row-${k.key_id}`}
                      className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-4 py-3.5 last:border-b-0"
                    >
                      <KeyRound className="h-4 w-4 shrink-0 text-slate-400" />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[14px] font-medium text-slate-900">{k.name}</span>
                          <code className="rounded bg-slate-100 px-1.5 py-0.5 text-[12px] text-slate-700">{k.key_prefix}</code>
                          <span className={`inline-flex rounded-full border px-2 py-0.5 text-[12px] ${st.tone}`}>{st.text}</span>
                        </div>
                        <div className="mt-1 flex flex-wrap gap-3 text-[12px] text-slate-500">
                          <span>สิทธิ์: {k.scopes.join(", ")}</span>
                          <span>เรียกใช้ {k.call_count.toLocaleString("th-TH")} ครั้ง</span>
                          <span>ใช้ล่าสุด: {thaiDate(k.last_used_at, true)}</span>
                          <span>หมดอายุ: {k.expires_at ? thaiDate(k.expires_at) : "ไม่กำหนด"}</span>
                        </div>
                      </div>
                      {k.status === "active" && (
                        <button
                          type="button"
                          className="f-btn border-rose-200 text-rose-700 hover:bg-rose-50"
                          onClick={() => handleRevoke(k.key_id)}
                        >
                          ยกเลิกกุญแจ
                        </button>
                      )}
                    </div>
                  );
                })}
              </Card>
            )}
          </div>

          <Card className="p-5">
            <h2 className="text-[16px] font-semibold text-slate-900">ตัวอย่างการเชื่อมต่อจากระบบภายนอก</h2>
            <p className="mt-1 text-[13px] text-slate-600">
              นำที่อยู่เชื่อมต่อและรหัสกุญแจไปวางในแอปส่วนที่ 3 หรือใช้คำสั่งด้านล่างเพื่อทดสอบค้นข่าว
            </p>
            <div className="mt-4 space-y-4">
              <div>
                <div className="mb-1 flex items-center justify-between text-[13px] font-medium text-slate-700">
                  <span>ทดสอบผ่านบรรทัดคำสั่ง (Windows PowerShell)</span>
                  <button type="button" className="f-btn !px-2.5 !py-1 text-[12px]" onClick={() => void copy(curlSnippet)}>
                    <Copy className="h-3.5 w-3.5" /> คัดลอกคำสั่ง
                  </button>
                </div>
                <pre className="overflow-x-auto rounded-lg bg-slate-900 p-3 text-[12px] text-slate-100">
                  <code>{curlSnippet}</code>
                </pre>
              </div>
              <div>
                <div className="mb-1 flex items-center justify-between text-[13px] font-medium text-slate-700">
                  <span>ตัวอย่างการเชื่อมกับ Claude Agent SDK (Python)</span>
                  <button type="button" className="f-btn !px-2.5 !py-1 text-[12px]" onClick={() => void copy(sdkSnippet)}>
                    <Copy className="h-3.5 w-3.5" /> คัดลอกโค้ด
                  </button>
                </div>
                <pre className="overflow-x-auto rounded-lg bg-slate-900 p-3 text-[12px] text-slate-100">
                  <code>{sdkSnippet}</code>
                </pre>
              </div>
            </div>
          </Card>

          <div>
            <h2 className="mb-2 text-[16px] font-semibold text-slate-900">ประวัติการเรียกดูข้อมูลล่าสุด</h2>
            <Card>
              {audit.length === 0 ? (
                <div className="px-4 py-6 text-[13px] text-slate-500">ยังไม่มีประวัติการเรียกดูข้อมูล</div>
              ) : (
                audit.slice(0, 15).map((a) => {
                  const st = AUDIT_STATUS[a.status] || AUDIT_STATUS.ok;
                  return (
                    <div key={a.audit_id} className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-4 py-2.5 text-[13px] last:border-b-0">
                      <span className="w-36 text-slate-500">{thaiDate(a.at, true)}</span>
                      <span className="font-medium text-slate-800">{a.actor}</span>
                      <code className="rounded bg-slate-100 px-1.5 py-0.5 text-[12px] text-slate-700">{a.tool}</code>
                      <span className={`inline-flex rounded-full border px-2 py-0.5 text-[12px] ${st.tone}`}>{st.text}</span>
                      <span className="text-slate-600">{a.rows} รายการ</span>
                      {a.error_code && <span className="text-[12px] text-rose-700">({a.error_code})</span>}
                      {a.latency_ms !== null && <span className="ml-auto text-[12px] text-slate-400">{a.latency_ms} ms</span>}
                    </div>
                  );
                })
              )}
            </Card>
          </div>
        </div>
      )}
    </Page>
  );
};
