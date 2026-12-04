import { AuthUser, getStoredSession } from "../api";

const API_BASE = "/api";

/** Calls the desk API and turns every failure into one short Thai sentence a person can act on. */
async function apiFetch<T>(path: string, user: AuthUser | null, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (!headers.has("Content-Type") && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const session = getStoredSession();
  if (session?.token) headers.set("Authorization", `Bearer ${session.token}`);
  let resp: Response;
  try {
    resp = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch {
    throw new Error("ติดต่อระบบไม่ได้ ตรวจการเชื่อมต่อแล้วลองใหม่");
  }
  if (resp.ok) return resp.json() as Promise<T>;
  let detail = "";
  try {
    const data = (await resp.json()) as { detail?: unknown };
    if (typeof data.detail === "string") detail = data.detail;
  } catch {
    // not JSON
  }
  const thai = /[\u0E00-\u0E7F]/.test(detail);
  if (resp.status === 401) throw new Error("หมดเวลาการเข้าใช้ กรุณาเข้าสู่ระบบใหม่");
  if (resp.status === 403) throw new Error(thai ? detail : "บทบาทของคุณใช้งานส่วนนี้ไม่ได้");
  if (resp.status === 404) throw new Error(thai ? detail : "ไม่พบข้อมูลนี้ อาจถูกลบไปแล้ว");
  if (resp.status === 413) throw new Error("ไฟล์ใหญ่เกินกำหนด");
  if (resp.status === 422) throw new Error("ข้อมูลที่กรอกยังไม่ครบหรือยาวเกินกำหนด");
  if (resp.status >= 500) throw new Error("ระบบขัดข้องชั่วคราว ลองใหม่อีกครั้ง");
  throw new Error(thai ? detail : "ทำรายการไม่สำเร็จ ลองใหม่อีกครั้ง");
}

export type Role = "admin" | "user" | "reviewer" | "viewer";
export type ReviewState = "unchecked" | "waiting" | "confirmed" | "corrected" | "rejected";

export interface NewsCard {
  item_id: string;
  title: string;
  summary: string;
  source_key: string;
  source_label: string;
  category: string;
  topic?: string | null;
  publisher?: string | null;
  agency?: string | null;
  tags: string[];
  provinces: string[];
  importance: "high" | "normal" | "low";
  published_at: string | null;
  review_status: ReviewState;
  review_reason?: string | null;
  has_file: boolean;
  starred: boolean;
  hidden: boolean;
  url?: string | null;
}

export interface AiResult {
  result_id: number;
  item_id: string;
  instructions_version: number;
  engine: string;
  outcome: "ai" | "basic" | "failed";
  summary: string;
  business_angle: string;
  suggested_category: string | null;
  suggested_tags: string[];
  organisations: string[];
  seconds: number | null;
  problem: string | null;
  verdict: "good" | "needs_fix" | "wrong" | null;
  verdict_note: string;
  created_at: string;
  title?: string;
  category?: string;
  source_label?: string;
  source_key?: string;
  original_summary?: string;
}

export interface NewsDetail extends NewsCard {
  body: string;
  business_note: string;
  note: string;
  version: number;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  added_by?: string | null;
  ai: AiResult | null;
  history: { actor: string; action: string; note: string; changes: Record<string, { from: unknown; to: unknown }>; created_at: string }[];
}

export interface Topic {
  topic_id: number;
  name: string;
  keywords: string[];
  sources: string[];
  total: number;
  recent: number;
}

export interface SourceSummary {
  key: string;
  label: string;
  enabled: boolean;
  last_imported_at: string | null;
  total: number;
  recent: number;
  newest: string | null;
}

export interface Overview {
  total: number;
  waiting_review: number;
  newest: string | null;
  starred: number;
  sources: SourceSummary[];
  highlights: NewsCard[];
  topics: Topic[];
}

export interface NewsPage {
  items: NewsCard[];
  total: number;
  page: number;
  size: number;
  by_source: Record<string, number>;
}

export interface ImportRun {
  run_id: string;
  source_key: string;
  source_label: string;
  started_by: string;
  started_at: string;
  finished_at: string | null;
  status: "running" | "done" | "partial" | "failed";
  message: string;
  items_new: number;
  items_updated: number;
  items_unchanged: number;
  items_failed: number;
  problems: { file: string; reason: string }[];
}

export interface SourceAdmin {
  key: string;
  label: string;
  description: string;
  enabled: boolean;
  auto_daily: boolean;
  importable: boolean;
  folder_found: boolean | null;
  files_available: number | null;
  total: number;
  waiting: number;
  newest: string | null;
  last_imported_at: string | null;
  last_run: { status: string; message: string; started_at: string } | null;
}

export interface AiVersionStats {
  version: number;
  analysed: number;
  by_ai: number;
  good: number;
  needs_fix: number;
  wrong: number;
  unrated: number;
  avg_seconds: number | null;
}

export interface AiOverview {
  engine: { name: string; connected: boolean };
  active_version: number;
  current: AiVersionStats | null;
  by_version: AiVersionStats[];
  by_category: { category: string; analysed: number; good: number; bad: number; category_differs: number }[];
  not_analysed: number;
  job: {
    running?: boolean;
    stop?: boolean;
    done?: number;
    total?: number;
    limit?: number;
    last_result?: { checked?: number; ai?: number; basic?: number; failed?: number; stopped?: boolean; error?: string };
  };
}

export interface Instructions {
  version: number;
  instructions: string;
  note: string;
  is_active: boolean;
  created_by: string;
  created_at: string;
}

const j = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export const desk = {
  overview: (u: AuthUser) => apiFetch<Overview>("/v1/desk/overview", u),
  news: (u: AuthUser, params: Record<string, string | number | boolean | undefined>) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "" && v !== false) qs.set(k, String(v));
    });
    return apiFetch<NewsPage>(`/v1/desk/news?${qs.toString()}`, u);
  },
  detail: (u: AuthUser, id: string) => apiFetch<NewsDetail>(`/v1/desk/news/${id}`, u),
  mark: (u: AuthUser, id: string, body: { starred?: boolean; hidden?: boolean; note?: string }) =>
    apiFetch<{ starred: boolean; hidden: boolean; note: string }>(`/v1/desk/news/${id}/mark`, u, j(body)),
  askReview: (u: AuthUser, id: string, reason: string) =>
    apiFetch<{ message: string }>(`/v1/desk/news/${id}/ask-review`, u, j({ reason })),
  analyze: (u: AuthUser, id: string) => apiFetch<AiResult>(`/v1/desk/news/${id}/analyze`, u, { method: "POST" }),
  topics: (u: AuthUser) => apiFetch<Topic[]>("/v1/desk/topics", u),
  addTopic: (u: AuthUser, body: { name: string; keywords: string[]; sources: string[] }) =>
    apiFetch<Topic>("/v1/desk/topics", u, j(body)),
  deleteTopic: (u: AuthUser, id: number) => apiFetch<{ ok: boolean }>(`/v1/desk/topics/${id}`, u, { method: "DELETE" }),
  addNews: (u: AuthUser, body: { title: string; text: string; url?: string; category?: string }) =>
    apiFetch<{ item_id: string; result: string; message: string }>("/v1/desk/news", u, j(body)),
  addFile: (u: AuthUser, form: FormData) =>
    apiFetch<{ item_id: string; result: string; message: string }>("/v1/desk/news/file", u, { method: "POST", body: form }),
  reviewList: (u: AuthUser, state: string, source = "") =>
    apiFetch<{ counts: Record<string, number>; items: NewsCard[] }>(`/v1/desk/review?state=${state}&source=${source}`, u),
  review: (
    u: AuthUser,
    id: string,
    body: { action: "confirm" | "correct" | "reject"; changes?: Record<string, unknown>; note?: string }
  ) => apiFetch<{ message: string; review_status: ReviewState }>(`/v1/desk/review/${id}`, u, j(body)),
  sources: (u: AuthUser) => apiFetch<SourceAdmin[]>("/v1/desk/sources", u),
  patchSource: (u: AuthUser, key: string, body: { enabled?: boolean; auto_daily?: boolean }) =>
    apiFetch<SourceAdmin>(`/v1/desk/sources/${key}`, u, { method: "PATCH", body: JSON.stringify(body) }),
  importSource: (u: AuthUser, key: string) =>
    apiFetch<{ status: string; message: string }>(`/v1/desk/sources/${key}/import`, u, { method: "POST" }),
  imports: (u: AuthUser) => apiFetch<ImportRun[]>("/v1/desk/imports?limit=30", u),
  aiOverview: (u: AuthUser) => apiFetch<AiOverview>("/v1/desk/ai/overview", u),
  aiResults: (u: AuthUser, verdict: string) => apiFetch<AiResult[]>(`/v1/desk/ai/results?verdict=${verdict}&limit=30`, u),
  aiVerdict: (u: AuthUser, id: number, verdict: string, note: string) =>
    apiFetch<{ ok: boolean }>(`/v1/desk/ai/results/${id}/verdict`, u, j({ verdict, note })),
  aiRun: (u: AuthUser, limit: number) => apiFetch<{ started: boolean; message: string }>("/v1/desk/ai/run", u, j({ limit })),
  aiStop: (u: AuthUser) => apiFetch<{ ok: boolean; message: string }>("/v1/desk/ai/stop", u, { method: "POST" }),
  instructions: (u: AuthUser) => apiFetch<Instructions[]>("/v1/desk/ai/instructions", u),
  saveInstructions: (u: AuthUser, instructions: string, note: string) =>
    apiFetch<Instructions>("/v1/desk/ai/instructions", u, j({ instructions, note })),
  useInstructions: (u: AuthUser, version: number) =>
    apiFetch<{ ok: boolean }>(`/v1/desk/ai/instructions/${version}/use`, u, { method: "POST" }),
};

/** Opens a stored file (PDF) in a new tab; the API needs the sign-in token, so we fetch it first. */
export async function openFile(itemId: string): Promise<void> {
  const token = getStoredSession()?.token;
  const resp = await fetch(`/api/v1/desk/news/${itemId}/file`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!resp.ok) throw new Error("เปิดไฟล์ไม่ได้");
  const url = URL.createObjectURL(await resp.blob());
  window.open(url, "_blank", "noopener");
}

export const CATEGORIES = [
  "เทคโนโลยีและ AI",
  "นโยบายและหน่วยงานรัฐ",
  "อาชญากรรมและความปลอดภัย",
  "ภัยไซเบอร์",
  "กฎหมายและข้อบังคับ",
  "อื่น ๆ",
];

export const SOURCE_TONE: Record<string, string> = {
  ai: "bg-sky-50 text-sky-800 border-sky-200",
  gov: "bg-amber-50 text-amber-800 border-amber-200",
  police: "bg-rose-50 text-rose-800 border-rose-200",
  cyber: "bg-violet-50 text-violet-800 border-violet-200",
  law: "bg-emerald-50 text-emerald-800 border-emerald-200",
  manual: "bg-slate-100 text-slate-700 border-slate-300",
};

export const REVIEW_WORDS: Record<ReviewState, string> = {
  unchecked: "",
  waiting: "รอตรวจ",
  confirmed: "ตรวจแล้ว",
  corrected: "แก้ไขแล้ว",
  rejected: "ตัดออกแล้ว",
};

export function thaiDate(value: string | null | undefined, withTime = false): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("th-TH", {
    day: "numeric",
    month: "short",
    year: "2-digit",
    ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}),
  });
}

/** Runs an action and shows a short message instead of failing silently. */
export async function attempt(action: () => Promise<void>, onError: (text: string) => void): Promise<void> {
  try {
    await action();
  } catch (e) {
    onError(e instanceof Error ? e.message : "ทำรายการไม่สำเร็จ ลองใหม่อีกครั้ง");
  }
}
