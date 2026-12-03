import React, { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, ArrowRight, Bot, CheckCircle2, Clock, Globe, Upload } from "lucide-react";
import { AuthUser, apiFetch } from "../api";
import { CopyBlock } from "../components/CopyBlock";
import { JobTracker } from "../components/JobTracker";
import { StoresPanel } from "../components/StoresPanel";

type ShellKind = "bash" | "powershell";
type ConnectorTab = "connections" | "sources" | "catalog" | "upload";

interface SummaryData {
  services: Record<string, boolean>;
  channel_counts?: Record<string, number>;
  provider_counts?: Record<string, number>;
}

interface ConnectionRow {
  conn_id: string;
  type: string;
  status: string;
}

const DEV_AGENT_KEY = "n2b_dev_agent_key_001";
const DEV_MCP_KEY = "n2b_dev_mcp_key_001";
const DEV_WEBHOOK_KEY = "n2b_dev_webhook_key_001";

const CHANNEL_TYPES: Record<string, string[]> = {
  A: ["upload"],
  B: ["collector", "rss", "web", "url", "sitemap"],
  C: ["agent", "mcp"],
  D: ["webhook", "tinyfish", "searxng", "crawl4ai", "search"],
};

const STEPS_FLOW = [
  "1 รับเข้า (Gateway)",
  "2 อ่านและเก็บต้นฉบับ",
  "3 กำกับคำสำคัญ",
  "4 กราฟ + โน้ต Obsidian",
  "5 เทียบกฎหมาย",
  "6 ค้นหาสัญญาณ",
  "7 นำเข้า Ontology",
];

function jsonBody(shell: ShellKind, url: string, key: string, payload: Record<string, unknown>): string {
  const json = JSON.stringify(payload, null, 2);
  if (shell === "bash") {
    return [`curl -X POST "${url}" \\`, `  -H "Authorization: Bearer ${key}" \\`, `  -H "Content-Type: application/json" \\`, `  -d '${json}'`].join("\n");
  }
  const lines = Object.entries(payload).map(([k, v]) => `  ${k} = ${JSON.stringify(v)}`);
  return [
    `$body = @{`,
    ...lines,
    `} | ConvertTo-Json`,
    `Invoke-RestMethod -Method Post -Uri "${url}" \``,
    `  -Headers @{ Authorization = "Bearer ${key}" } \``,
    `  -ContentType "application/json; charset=utf-8" \``,
    `  -Body ([Text.Encoding]::UTF8.GetBytes($body))`,
  ].join("\n");
}

const Card: React.FC<{
  id: string;
  letter: string;
  title: string;
  subtitle: string;
  icon: React.ReactNode;
  connected: number;
  received: number;
  children: React.ReactNode;
}> = ({ id, letter, title, subtitle, icon, connected, received, children }) => (
  <section className="rounded-2xl border border-slate-200 bg-white p-5" data-testid={`channel-card-${id}`}>
    <header className="mb-3 flex flex-wrap items-start justify-between gap-3">
      <div className="flex items-start gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-md bg-[#0F6CBD] text-lg font-bold text-white">{letter}</span>
        <div>
          <h3 className="flex items-center gap-2 text-lg font-semibold text-slate-900">
            {icon}
            {title}
          </h3>
          <p className="text-sm text-slate-500">{subtitle}</p>
        </div>
      </div>
      <div className="text-right text-xs">
        <span
          data-testid={`channel-status-${id}`}
          className={`rounded-full px-2.5 py-1 font-semibold ${connected > 0 ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-900"}`}
        >
          {connected > 0 ? `เปิดใช้ ${connected} การเชื่อมต่อ` : "ยังไม่มีการเชื่อมต่อที่เปิดใช้"}
        </span>
        <div className="mt-1 text-slate-500" data-testid={`channel-received-${id}`}>
          ส่งเข้าระบบแล้ว {received.toLocaleString("th-TH")} รายการ
        </div>
      </div>
    </header>
    <div className="space-y-3">{children}</div>
  </section>
);

const Where: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="rounded-lg bg-blue-50 px-3 py-2 text-xs text-blue-900">
    <span className="font-semibold">จะเห็นผลที่: </span>
    {children}
  </div>
);

export const GuidePage: React.FC<{
  actor: AuthUser;
  onOpenConnectors: (tab: ConnectorTab) => void;
  onOpenJobs: () => void;
}> = ({ actor, onOpenConnectors, onOpenJobs }) => {
  const [shell, setShell] = useState<ShellKind>("bash");
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [connections, setConnections] = useState<ConnectionRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [jobs, setJobs] = useState<Array<{ id: string; label: string }>>([]);
  const [storesTick, setStoresTick] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);

  const canSend = actor.role !== "viewer";
  const isAdmin = actor.role === "admin";

  const origin = typeof window === "undefined" ? "http://127.0.0.1:13000" : window.location.origin;
  const host = typeof window === "undefined" ? "127.0.0.1" : window.location.hostname;
  const apiBase = `${origin}/api`;
  const mcpUrl = `http://${host}:8101/mcp`;

  const refresh = useCallback(async () => {
    try {
      const [sum, conns] = await Promise.all([
        apiFetch<SummaryData>("/v1/dashboard/summary", actor),
        apiFetch<ConnectionRow[]>("/v1/connections", actor),
      ]);
      setSummary(sum);
      setConnections(conns);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "โหลดสถานะไม่สำเร็จ");
    }
  }, [actor]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 6000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const connected = (letter: string) =>
    connections.filter((c) => c.status === "active" && CHANNEL_TYPES[letter].includes(c.type)).length;
  const received = (...keys: string[]) => keys.reduce((n, k) => n + (summary?.channel_counts?.[k] ?? 0), 0);

  const services = summary?.services ?? {};
  const serviceChips = useMemo(
    () => [
      ["postgres", "PostgreSQL"],
      ["redis", "Redis"],
      ["minio", "MinIO"],
      ["neo4j", "Neo4j"],
    ],
    [],
  );

  const stamp = () => Date.now().toString(36);

  const send = async (key: string, label: string, path: string, body: Record<string, unknown>) => {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<{ job_id: string; payload_id: string; duplicate?: boolean }>(path, actor, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setJobs((prev) => [{ id: res.job_id, label }, ...prev].slice(0, 6));
      setNotice(`${label}: ส่งแล้ว (${res.duplicate ? "ซ้ำ ระบบไม่สร้างใหม่" : "รับเข้าคิว"}) ติดตามด้านล่าง`);
      void refresh();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "ส่งข้อมูลไม่สำเร็จ");
    } finally {
      setBusy(null);
    }
  };

  const sendAgentSample = () => {
    const s = stamp();
    void send("agent", "ช่องทาง C (REST)", "/v1/ingest/documents", {
      source_id: "SRC-NEWS-03",
      type: "news",
      title: `ตัวอย่างจาก agent ${s}`,
      url: `https://example.com/n2b-guide/agent-${s}`,
      text: `สกมช. ประกาศแนวปฏิบัติการใช้ปัญญาประดิษฐ์ (AI) ที่เกี่ยวข้องกับข้อมูลส่วนบุคคล PDPA และการป้องกัน Deepfake ในหน่วยงานรัฐ (ข้อความทดสอบ ${s})`,
    });
  };

  const sendWebhookSample = () => {
    const s = stamp();
    void send("webhook", "ช่องทาง D (webhook TinyFish)", "/v1/webhooks/tinyfish", {
      source_id: "SRC-WEB-01",
      type: "news",
      title: `ตัวอย่างจากเว็บ ${s}`,
      url: `https://example.com/n2b-guide/web-${s}`,
      run_id: `tf-run-${s}`,
      text: `ผลเฝ้าระวังเว็บ: หน่วยงานรัฐเตรียมออกกฎเกณฑ์กำกับ AI และความมั่นคงปลอดภัยไซเบอร์ เพิ่มเติมจากเรื่อง PDPA (ข้อความทดสอบ ${s})`,
    });
  };

  const triggerCollector = async () => {
    setBusy("collector");
    setError(null);
    setNotice(null);
    try {
      await apiFetch("/v1/collector/run", actor, { method: "POST", body: JSON.stringify({ source_id: "SRC-RSS-01" }) });
      setNotice("สั่งตัวดึง RSS แล้ว รายการจะทยอยเข้า (ตัวเลข 'ส่งเข้าระบบแล้ว' ของช่องทาง B จะเพิ่ม) ดูรายละเอียดที่หน้าสถานะงาน");
      window.setTimeout(() => void refresh(), 4000);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "สั่งรันตัวดึงไม่สำเร็จ");
    } finally {
      setBusy(null);
    }
  };

  const uploadCurl = (kind: ShellKind) =>
    kind === "bash"
      ? [
          `KEY=${DEV_AGENT_KEY}`,
          `# 1) ขอที่อัปโหลด`,
          `curl -s -X POST "${apiBase}/v1/uploads" -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \\`,
          `  -d '{"filename":"report.pdf","type":"report","source_id":"SRC-UPLOAD-01","size":123456,"content_type":"application/pdf"}'`,
          `# → ได้ payload_id และ proxy_upload_path`,
          `# 2) ส่งไฟล์ตรงเข้า MinIO (ไม่ผ่าน API)`,
          `curl -X PUT "${origin}<proxy_upload_path>" -H "Content-Type: application/pdf" --data-binary @report.pdf`,
          `# 3) ยืนยัน แล้วระบบเริ่ม Step 1-7`,
          `curl -X POST "${apiBase}/v1/uploads/<payload_id>/commit" -H "Authorization: Bearer $KEY"`,
        ].join("\n")
      : [
          `$h = @{ Authorization = "Bearer ${DEV_AGENT_KEY}" }`,
          `$req = Invoke-RestMethod -Method Post -Uri "${apiBase}/v1/uploads" -Headers $h -ContentType "application/json" \``,
          `  -Body '{"filename":"report.pdf","type":"report","source_id":"SRC-UPLOAD-01","size":123456,"content_type":"application/pdf"}'`,
          `Invoke-RestMethod -Method Put -Uri ("${origin}" + $req.proxy_upload_path) -ContentType "application/pdf" -InFile ./report.pdf`,
          `Invoke-RestMethod -Method Post -Uri "${apiBase}/v1/uploads/$($req.payload_id)/commit" -Headers $h`,
        ].join("\n");

  const agentPayload = {
    source_id: "SRC-NEWS-03",
    type: "news",
    title: "หัวข้อข่าว",
    url: "https://example.com/news/1",
    text: "เนื้อหาที่ agent อ่านมา",
  };
  const webhookPayload = {
    source_id: "SRC-WEB-01",
    type: "news",
    title: "หัวข้อจากผลการเฝ้าเว็บ",
    url: "https://example.com/page",
    run_id: "run-001",
    text: "ข้อความ/markdown ที่ provider ดึงมา",
  };

  const mcpConfig = JSON.stringify(
    { mcpServers: { "news-to-biz": { url: mcpUrl, headers: { Authorization: `Bearer ${DEV_MCP_KEY}` } } } },
    null,
    2,
  );

  const contract = JSON.stringify(
    {
      payload_id: "P-xxxx",
      channel: "upload | collector | agent | webhook",
      provider: "ผู้ส่ง เช่น console, rss, mcp, tinyfish",
      source_id: "SRC-...",
      run_id: "รอบการดึง (ใช้ตรวจ idempotency)",
      content_hash: "sha256 ของเนื้อหา (ซ้ำ = ไม่สร้างใหม่)",
      type: "news | law | policy | report | ...",
      content: "ไฟล์หรือข้อความ",
      provenance: { actor: "ใคร", role: "บทบาท", observed_at: "เมื่อไร" },
    },
    null,
    2,
  );

  return (
    <div className="space-y-6" data-testid="guide-page">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-[20px] font-semibold text-slate-900">เริ่มต้นเชื่อมข้อมูล</h2>
          <p className="text-sm text-slate-500">
            เลือกช่องทาง A–D ส่งข้อมูลเข้า แล้วดูว่ามันเดินผ่าน Step 1–7 จนถึงปลายทาง 4 ฐานครบหรือไม่
          </p>
        </div>
        <div className="flex items-center gap-1 text-xs">
          <span className="text-slate-500">รูปแบบคำสั่ง:</span>
          {(["bash", "powershell"] as ShellKind[]).map((k) => (
            <button
              key={k}
              type="button"
              data-testid={`shell-${k}`}
              onClick={() => setShell(k)}
              className={`rounded-md px-2.5 py-1 font-semibold ${shell === k ? "bg-[#0F6CBD] text-white" : "border border-slate-200 bg-white text-slate-600"}`}
            >
              {k === "bash" ? "bash / curl" : "PowerShell"}
            </button>
          ))}
        </div>
      </div>

      {error && <div className="rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-800" data-testid="guide-error">{error}</div>}
      {notice && <div className="rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-800" data-testid="guide-notice">{notice}</div>}

      <section className="rounded-2xl border border-slate-200 bg-white p-5" data-testid="guide-overview">
        <h3 className="mb-3 text-lg font-semibold text-slate-900">ภาพรวม: ข้อมูลเดินทางอย่างไร</h3>
        <ol className="grid gap-3 md:grid-cols-4">
          <li className="rounded-xl bg-slate-50 p-3 text-sm">
            <div className="text-xs font-semibold text-slate-500">0 เตรียมระบบ</div>
            <code className="mt-1 block rounded bg-slate-900 px-2 py-1 text-[11px] text-emerald-200">docker compose up -d --build</code>
            <div className="mt-2 flex flex-wrap gap-1" data-testid="guide-services">
              {serviceChips.map(([k, label]) => (
                <span key={k} className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${services[k] ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"}`}>
                  {label} {services[k] ? "พร้อม" : "ยังไม่พร้อม"}
                </span>
              ))}
            </div>
          </li>
          <li className="rounded-xl bg-slate-50 p-3 text-sm">
            <div className="text-xs font-semibold text-slate-500">1 ส่งข้อมูลเข้า (A–D)</div>
            <p className="mt-1 text-slate-700">ทุกช่องทางถูกห่อเป็น <b>collected_payload</b> รูปแบบเดียวกัน พร้อมบันทึกว่าใครส่ง ช่องทางไหน รอบไหน</p>
          </li>
          <li className="rounded-xl bg-slate-50 p-3 text-sm">
            <div className="text-xs font-semibold text-slate-500">2 Gateway + Step 1–7</div>
            <p className="mt-1 text-slate-700">กันซ้ำด้วย hash → เก็บต้นฉบับ → กำกับคำ → กราฟ → เทียบกฎหมาย → สัญญาณ → Ontology</p>
          </li>
          <li className="rounded-xl bg-slate-50 p-3 text-sm">
            <div className="text-xs font-semibold text-slate-500">3 ตรวจปลายทาง 4 ฐาน</div>
            <p className="mt-1 text-slate-700">MinIO · PostgreSQL · Neo4j · Obsidian ต้องตรงกัน (ดูส่วนล่างของหน้านี้)</p>
          </li>
        </ol>
        <div className="mt-3 flex flex-wrap items-center gap-1 text-[11px] text-slate-600" data-testid="guide-steps-flow">
          {STEPS_FLOW.map((s, i) => (
            <React.Fragment key={s}>
              <span className="rounded-md bg-slate-100 px-2 py-1">{s}</span>
              {i < STEPS_FLOW.length - 1 && <ArrowRight className="h-3 w-3 text-slate-400" />}
            </React.Fragment>
          ))}
        </div>
        {!canSend && (
          <div className="mt-3 flex items-center gap-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">
            <AlertTriangle className="h-4 w-4" /> บทบาท viewer ดูได้อย่างเดียว ส่งข้อมูลไม่ได้ สลับเป็น user หรือ admin ที่มุมขวาบน
          </div>
        )}
      </section>

      <Card id="A" letter="A" title="อัปโหลดไฟล์" subtitle="คนในทีมส่ง PDF / Word / ข้อความ ผ่านหน้าเว็บ" icon={<Upload className="h-4 w-4" />} connected={connected("A")} received={received("upload")}>
        <p className="text-sm text-slate-700">เหมาะกับรายงาน เอกสารภายใน หรือไฟล์ที่ไม่มีลิงก์สาธารณะ ไฟล์ไปเก็บใน MinIO โดยตรง ไม่ผ่านตัว API</p>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            data-testid="guide-open-upload"
            onClick={() => onOpenConnectors("upload")}
            className="rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white"
          >
            ไปหน้าส่งเอกสาร
          </button>
        </div>
        <CopyBlock label="หรือส่งผ่าน API (ขั้นตอน 3 ครั้ง)" text={uploadCurl(shell)} testId="guide-snippet-A" />
        <Where>MinIO <code>raw/</code> → <code>parsed/</code> → หน้า สำรวจข้อมูล และกราฟใน Neo4j</Where>
      </Card>

      <Card id="B" letter="B" title="ตัวดึงอัตโนมัติ (Collector)" subtitle="ตั้งเวลาดึง RSS / เว็บหน่วยงาน / ค้นจากคำสำคัญ" icon={<Clock className="h-4 w-4" />} connected={connected("B")} received={received("collector")}>
        <p className="text-sm text-slate-700">
          เปิดไว้แล้วจะดึงตามตารางเวลา (cron) ไม่ต้องทำอะไรเพิ่ม เพิ่มแหล่งใหม่ได้ที่แท็บ "ขอเพิ่มแหล่ง" ผู้ดูแลต้องอนุมัติก่อน
        </p>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            data-testid="guide-run-collector"
            disabled={!isAdmin || busy === "collector"}
            title={isAdmin ? undefined : "เฉพาะ admin"}
            onClick={() => void triggerCollector()}
            className="rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {busy === "collector" ? "กำลังสั่ง..." : "รันตัวดึง RSS ตอนนี้"}
          </button>
          <button type="button" onClick={() => onOpenConnectors("sources")} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
            ดูแหล่งที่เปิดใช้
          </button>
          <button type="button" onClick={() => onOpenConnectors("catalog")} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
            ขอเพิ่มแหล่ง
          </button>
        </div>
        <Where>หน้า สถานะงาน (channel=collector) → ตัวเลขช่องทาง B ด้านบนเพิ่มขึ้น</Where>
      </Card>

      <Card id="C" letter="C" title="AI agent (REST และ MCP)" subtitle="เอเจนต์อ่านข่าวมาแล้วส่งเข้า หรือสั่งค้น/ดึงผ่านเครื่องมือ MCP" icon={<Bot className="h-4 w-4" />} connected={connected("C")} received={received("agent")}>
        <p className="text-sm text-slate-700">
          ใช้ API key ของการเชื่อมต่อ (หน้า การเชื่อมต่อ → หมุนคีย์) คีย์ด้านล่างเป็นคีย์ <b>ทดลอง dev</b> เปลี่ยนก่อนใช้งานจริง
        </p>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            data-testid="guide-send-agent"
            disabled={!canSend || busy === "agent"}
            onClick={sendAgentSample}
            className="rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {busy === "agent" ? "กำลังส่ง..." : "ลองส่งข่าวตัวอย่างเดี๋ยวนี้"}
          </button>
          <button type="button" onClick={() => onOpenConnectors("connections")} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
            จัดการคีย์
          </button>
        </div>
        <CopyBlock label="REST: ส่งข้อความเข้า" text={jsonBody(shell, `${apiBase}/v1/ingest/documents`, DEV_AGENT_KEY, agentPayload)} testId="guide-snippet-C-rest" />
        <CopyBlock label="MCP: ตั้งค่าใน Cursor / Claude (mcp.json)" text={mcpConfig} testId="guide-snippet-C-mcp" />
        <p className="text-xs text-slate-500">
          เครื่องมือ MCP: submit_document, submit_urls, request_upload/commit_upload, propose_keywords, get_job_status, search_web, fetch_url, search_evidence
        </p>
        <Where>หน้า สถานะงาน (channel=agent) → หน้า สำรวจข้อมูล พร้อมหลักฐานต้นฉบับ</Where>
      </Card>

      <Card id="D" letter="D" title="TinyFish และเครื่องมือโอเพนซอร์ส" subtitle="ค้นหา/ดึงเว็บด้วย SearXNG, Crawl4AI หรือ TinyFish แล้วส่งผลเข้า" icon={<Globe className="h-4 w-4" />} connected={connected("D")} received={received("webhook", "search")}>
        <p className="text-sm text-slate-700">
          มี 2 แบบ: <b>(1) provider ส่งผลมาที่ webhook</b> (เช่น TinyFish Monitor) หรือ <b>(2) ให้ระบบค้น/ดึงเองด้วยเครื่องมือโอเพนซอร์ส</b> (ต้องเปิดโปรไฟล์ crawl) ส่วนไหนไม่ได้ตั้งค่าไว้ ระบบจะบอกว่ายังไม่พร้อมแทนที่จะเงียบ
        </p>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            data-testid="guide-send-webhook"
            disabled={!canSend || busy === "webhook"}
            onClick={sendWebhookSample}
            className="rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {busy === "webhook" ? "กำลังส่ง..." : "จำลอง webhook จาก TinyFish"}
          </button>
        </div>
        <CopyBlock label="(1) Webhook: provider = tinyfish | crawl4ai | searxng | generic" text={jsonBody(shell, `${apiBase}/v1/webhooks/tinyfish`, DEV_WEBHOOK_KEY, webhookPayload)} testId="guide-snippet-D-webhook" />
        <CopyBlock
          label="(2) เปิดเครื่องมือโอเพนซอร์ส (SearXNG + Crawl4AI)"
          text={["docker compose --profile crawl up -d", "# ใน .env (ค่าเริ่มต้นดึงด้วย http_bs4 อยู่แล้ว)", "FETCH_PROVIDER=crawl4ai", "SEARCH_PROVIDER=searxng"].join("\n")}
          testId="guide-snippet-D-crawl"
        />
        <CopyBlock label="ลองค้นผ่าน API" text={jsonBody(shell, `${apiBase}/v1/tools/search`, DEV_AGENT_KEY, { query: "ร่างกฎหมาย AI ประเทศไทย", limit: 5 })} testId="guide-snippet-D-search" />
        <Where>หน้า สถานะงาน (channel=webhook, provider=tinyfish) และตัวเลข provider ที่หน้าหลัก</Where>
      </Card>

      {jobs.length > 0 && (
        <section className="space-y-2" data-testid="guide-jobs">
          <div className="flex items-center justify-between">
            <h3 className="text-lg font-semibold text-slate-900">ข้อมูลที่เพิ่งส่ง (ติดตามสด)</h3>
            <button type="button" onClick={onOpenJobs} className="text-xs text-blue-700 underline">
              ดูทั้งหมดที่หน้าสถานะงาน
            </button>
          </div>
          {jobs.map((j) => (
            <JobTracker key={j.id} actor={actor} jobId={j.id} label={j.label} onDone={() => setStoresTick((n) => n + 1)} />
          ))}
        </section>
      )}

      <StoresPanel actor={actor} refreshKey={storesTick} />

      <details className="rounded-xl border border-slate-200 bg-white p-4 text-sm" data-testid="guide-contract">
        <summary className="cursor-pointer font-medium text-slate-800">ทุกช่องทางส่งข้อมูลหน้าตาเดียวกัน (collected_payload)</summary>
        <div className="mt-3">
          <CopyBlock label="รูปแบบที่ Gateway เก็บ" text={contract} />
        </div>
      </details>

      <details className="rounded-xl border border-slate-200 bg-white p-4 text-sm" data-testid="guide-troubleshooting">
        <summary className="cursor-pointer font-medium text-slate-800">ส่งแล้วไม่เห็นผล? ตรวจตามนี้</summary>
        <ul className="mt-3 list-disc space-y-1.5 pl-5 text-slate-700">
          <li>สถานะงานเป็น <b>duplicate</b> = เคยส่งเนื้อหาเดียวกันแล้ว (ตั้งใจให้ไม่สร้างซ้ำ) เปลี่ยนข้อความแล้วลองใหม่</li>
          <li>สถานะ <b>tagged</b> ค้างและไม่เข้ากราฟ = ข้อความไม่ตรงคำสำคัญที่ใช้งานอยู่ (Step 3 กรองออก) ดูหน้า คำสำคัญ</li>
          <li>สถานะ <b>fail</b> = ดูข้อความผิดพลาดในหน้า สถานะงาน และ stream <code>n2b:dlq</code> (งานเสียไม่ทำให้งานอื่นหยุด)</li>
          <li>401/403 = คีย์ผิดหรือบทบาท viewer · 429 = เกินโควตารายวันของการเชื่อมต่อ</li>
          <li>ฐานไม่ตรงกัน (แดง) = กดตรวจอีกครั้งหลังรอ ~20 วินาที ถ้ายังแดงดูตัวอย่าง ID ที่ขาดในรายละเอียด</li>
          <li>ช่องทาง D ไม่ตอบ = ยังไม่ได้ <code>docker compose --profile crawl up -d</code> หรือยังไม่ได้ตั้งค่า provider</li>
        </ul>
      </details>

      <div className="flex items-center gap-2 text-xs text-slate-400">
        <CheckCircle2 className="h-3.5 w-3.5" /> หน้านี้รีเฟรชสถานะช่องทางทุก 6 วินาที
      </div>
    </div>
  );
};
