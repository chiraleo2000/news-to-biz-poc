/** Shared studio constants (labels, presets). */

export const BUCKET_LABELS: Record<string, string> = {
  policy: "นโยบาย",
  news: "ข่าว",
  trend: "เทรนด์",
  agenda: "วาระ",
  budget: "งบประมาณ",
  technology: "เทคโนโลยี",
  market: "ตลาด",
  domain: "โดเมนงาน",
  agency: "หน่วยงาน",
  laws: "กฎหมาย",
  presales: "ก่อนขาย",
  postsales: "หลังขาย",
  capability: "ความสามารถ",
  partners: "พาร์ทเนอร์",
};

export const INTERNAL_DB_LABELS: Record<string, string> = {
  laws: "กฎหมาย",
  standards: "มาตรฐาน",
  presales: "ก่อนขาย",
  postsales: "หลังขาย",
  partners: "พาร์ทเนอร์",
  capability: "ความสามารถของเรา",
  agency: "หน่วยงาน",
  domain: "โดเมนที่โฟกัส",
};

export const METHOD_LABELS: Record<string, string> = {
  upload: "Upload",
  linked_site: "Linked Site",
  ai_agent: "AI Agent",
  web_monitor: "Web Monitor",
  line_webhook: "LINE Webhook",
};

export const PRESET_NEWS_URLS: Array<{ label: string; url: string }> = [
  { label: "mdes.go.th", url: "https://www.mdes.go.th/news" },
  { label: "ncsa.or.th", url: "https://www.ncsa.or.th/" },
  { label: "blognone.com", url: "https://www.blognone.com/" },
  { label: "thaicert.or.th", url: "https://www.thaicert.or.th/" },
];

/** Plain-Thai wording for how a record entered the system (replaces codes such as S1 / upload / minio). */
export const SOURCE_KIND_TH: Record<string, string> = {
  upload: "ไฟล์อัปโหลด",
  linked_site: "เว็บข่าวออนไลน์",
  ai_agent: "AI Agent ส่งเข้า",
  web_monitor: "เฝ้าเว็บอัตโนมัติ",
  line_webhook: "ข้อความ LINE",
};

export const CHANNEL_TH: Record<string, string> = {
  upload: "อัปโหลดไฟล์",
  collector: "ตัวดึงอัตโนมัติ (RSS / เว็บ)",
  sibling: "ศูนย์ข่าวเครือข่าย",
  agent: "AI Agent",
  line: "ข้อความ LINE",
  webhook: "เฝ้าเว็บอัตโนมัติ",
  console: "ป้อนผ่านหน้าเว็บ",
  mcp: "AI Agent (MCP)",
  api: "เชื่อมต่อ API",
};

/** How far the automatic pipeline got with one record, in words a business user understands. */
export const STAGE_TH: Record<string, { label: string; tone: "neutral" | "info" | "healthy" | "warning" }> = {
  raw: { label: "เก็บข้อมูลดิบแล้ว", tone: "neutral" },
  tagged: { label: "คัดกรองแล้ว", tone: "info" },
  graph: { label: "เชื่อมกราฟแล้ว", tone: "info" },
  signal: { label: "พบสัญญาณแล้ว", tone: "warning" },
  opportunity: { label: "วิเคราะห์เป็นโอกาสแล้ว", tone: "healthy" },
};

export const FORMAT_TH: Record<string, string> = { web: "หน้าเว็บ", txt: "ข้อความ", md: "ข้อความ", json: "JSON", html: "หน้าเว็บ" };

export const AUTO_STATUS_TEXT = "อัตโนมัติ · ทำงานปกติ";

/** Plain-Thai Explore tab names (shared by the rail, breadcrumb and the Explore page). */
export const EXPLORE_TAB_TH: Record<string, string> = {
  assets: "ค้นหาข้อมูลและที่มา",
  graph: "ความเชื่อมโยงของข้อมูล",
  trends: "คำที่กำลังมาแรง",
  signals: "โอกาสทางธุรกิจ",
  knowledge: "คลังข้อมูลภายในองค์กร",
};

const STATUS_LABEL_TH: Record<string, string> = {
  active: "ใช้งานอยู่",
  inactive: "ปิดใช้งาน",
  disabled: "ปิดใช้งาน",
  paused: "พักไว้",
  draft: "ร่าง",
  tested: "ทดสอบแล้ว",
  approved: "อนุมัติแล้ว",
  pending: "รอดำเนินการ",
  error: "ผิดพลาด",
  failed: "ผิดพลาด",
  rejected: "ไม่อนุมัติ",
};

/** Plain-Thai status text (falls back to the raw value when unknown). */
export const statusTh = (s: string | null | undefined): string => (s ? STATUS_LABEL_TH[s.toLowerCase()] ?? s : "—");

export const CONNECTION_TYPE_TH: Record<string, string> = {
  upload: "อัปโหลดไฟล์",
  collector: "ตัวดึงอัตโนมัติ",
  agent: "AI Agent",
  mcp: "AI Agent (MCP)",
  webhook: "เฝ้าเว็บ (Webhook)",
  api: "เชื่อมต่อ API",
  search: "ค้นเว็บโอเพนซอร์ส",
};
