export type RoleType = "admin" | "user" | "viewer";

export interface AuthUser {
  user_id: string;
  email: string;
  display_name: string;
  role: RoleType;
}

export interface DemoAccountInfo {
  role: RoleType;
  email: string;
  display_name: string;
  summary: string;
}

const API_BASE = "/api";
const TOKEN_KEY = "n2b_access_token";
const USER_KEY = "n2b_auth_user";

export function getStoredSession(): { token: string; user: AuthUser } | null {
  const token = sessionStorage.getItem(TOKEN_KEY);
  const rawUser = sessionStorage.getItem(USER_KEY);
  if (!token || !rawUser) return null;
  try {
    return { token, user: JSON.parse(rawUser) as AuthUser };
  } catch {
    return null;
  }
}

export function storeSession(token: string, user: AuthUser): void {
  sessionStorage.setItem(TOKEN_KEY, token);
  sessionStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession(): void {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(USER_KEY);
}

export async function apiFetch<T>(
  path: string,
  user: AuthUser | null,
  init: RequestInit = {}
): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (!headers.has("Content-Type") && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const session = getStoredSession();
  if (session?.token) {
    headers.set("Authorization", `Bearer ${session.token}`);
  } else if (user) {
    headers.set("X-N2B-Actor", user.email);
    headers.set("X-N2B-Role", user.role);
  }

  const resp = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!resp.ok) {
    let msg = `${resp.status} ${resp.statusText}`;
    try {
      const data = (await resp.json()) as { detail?: string | Array<{ msg?: string }>; error?: string };
      if (Array.isArray(data.detail)) {
        msg = data.detail.map((d) => d.msg || JSON.stringify(d)).join("; ") || msg;
      } else {
        msg = data.detail || data.error || msg;
      }
    } catch {
      // ignore JSON parse failure on non-JSON error
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

export async function sha256Hex(file: File): Promise<string | null> {
  if (!globalThis.crypto?.subtle) {
    return null;
  }
  const buf = await file.arrayBuffer();
  const digest = await globalThis.crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}


/** Foundry status-pill classes for pipeline job states (light Fluent palette). */
export function jobStateBadgeClass(state: string): string {
  if (state === "stored") return "bg-[#E6F4EA] text-[#107C41]";
  if (state === "tagged") return "bg-[#EBF3FC] text-[#0F6CBD]";
  if (state === "duplicate") return "bg-[#FFF4CE] text-[#8A5100]";
  if (state === "fail") return "bg-[#FDE7E9] text-[#C50F1F]";
  return "bg-[#F0F2F5] text-[#424242]";
}

/* ------------------------------------------------------------------------------------------------
 * Microsoft Foundry studio domain types + typed fetchers
 * Every fetcher normalises the payload so that callers never crash on a missing field.
 * ---------------------------------------------------------------------------------------------- */

export type Origin = "online" | "on_prem" | "hybrid";
export type OwnerScope = "online" | "on_prem" | "hybrid";
export type IngestionMethod = "upload" | "linked_site" | "ai_agent" | "web_monitor" | "line_webhook";
export type AssetKind = "online" | "on_prem";

export interface OwnerRef {
  owner_id: string;
  name: string;
  email?: string | null;
}

export interface OwnerStats {
  sources_count: number;
  active_sources_count: number;
  online_records_count: number;
  on_prem_records_count: number;
  signals_count: number;
  open_quarantine_count: number;
  pending_requests_count: number;
  last_ingested_at: string | null;
  health: string;
}

export interface OwnerAssignedSource {
  source_id: string;
  name: string;
  status: string;
  data_origin: string;
  provider: string | null;
  bucket: string | null;
  schedule_cron: string | null;
  last_run_at: string | null;
  url?: string | null;
}

export interface DataOwnerWithStats {
  owner_id: string;
  name: string;
  email: string;
  department: string;
  role_title: string;
  scope: OwnerScope;
  owned_buckets: string[];
  owned_internal_dbs: string[];
  sla_hours: number;
  status: "active" | "inactive" | string;
  notes: string;
  stats: OwnerStats;
  assigned_sources: OwnerAssignedSource[];
}

export interface DataOwnerSummary {
  total_owners: number;
  active_owners: number;
  unassigned_sources: number;
  unassigned_assets: number;
  open_quarantine: number;
  pending_requests: number;
}

export interface DataOwnersResponse {
  items: DataOwnerWithStats[];
  summary: DataOwnerSummary;
}

export interface DataOwnerInput {
  owner_id?: string;
  name?: string;
  email?: string;
  department?: string;
  role_title?: string;
  scope?: OwnerScope;
  owned_buckets?: string[];
  owned_internal_dbs?: string[];
  sla_hours?: number;
  status?: string;
  notes?: string;
}

export type AssignTargetType = "source" | "connection" | "raw_record" | "internal_record" | "bucket";

export interface DataAssetRow {
  asset_kind: AssetKind;
  asset_id: string;
  title: string;
  data_origin: "online" | "on_prem";
  ingestion_method: IngestionMethod | string | null;
  channel: string | null;
  provider: string | null;
  source_id: string | null;
  source_name: string | null;
  source_url: string | null;
  file_format: string | null;
  content_type: string | null;
  /** Where the link points: the article itself, an upstream file, or the news hub it came from. */
  source_url_kind: "original" | "provenance" | "hub" | "reference" | "none" | string;
  /** First ~260 characters of the ORIGINAL input (news text, uploaded file text, library record). */
  input_preview: string;
  filename: string | null;
  raw_url: string;
  type: string | null;
  bucket: string | null;
  doc_version: number | null;
  supersedes_id: string | null;
  cites_raw_id: string | null;
  owner: OwnerRef | null;
  submitted_by: string | null;
  stage: number | string | null;
  stages_completed: Record<string, boolean>;
  relevance_score: number | null;
  keywords: string[];
  counts: {
    chunks: number;
    evidence: number;
    signals: number;
    deltas: number;
    opportunities: number;
    graph_nodes: number;
  };
  minio_keys: string[];
  published_at: string | null;
  observed_at: string | null;
}

export interface DataAssetsSummary {
  total_assets: number;
  online_assets: number;
  on_prem_assets: number;
  with_url: number;
  uploaded_files: number;
  fused_to_graph: number;
  opportunities_linked: number;
}

export interface DataAssetFacets {
  origins: string[];
  channels: string[];
  ingestion_methods: string[];
  types: string[];
  buckets: string[];
  formats: string[];
  owners: OwnerRef[];
}

export interface DataAssetsResponse {
  items: DataAssetRow[];
  total: number;
  summary: DataAssetsSummary;
  facets: DataAssetFacets;
}

export interface DataAssetQuery {
  origin?: string;
  channel?: string;
  ingestion_method?: string;
  type?: string;
  bucket?: string;
  owner_id?: string;
  source_id?: string;
  stage?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export type LooseRecord = Record<string, unknown>;

export interface LineageDetail {
  asset?: LooseRecord;
  payload?: LooseRecord | null;
  raw_record?: LooseRecord | null;
  chunks: LooseRecord[];
  tagged: LooseRecord | LooseRecord[] | null;
  graph_nodes: LooseRecord[];
  graph_edges: LooseRecord[];
  regulatory_deltas: LooseRecord[];
  signals: LooseRecord[];
  analysis_results: LooseRecord[];
  opportunities: LooseRecord[];
  evidence_quotes: LooseRecord[];
  obsidian_note: LooseRecord | null;
  jobs: LooseRecord[];
  stages_completed: Record<string, boolean>;
  /** The original input text (up to 4,000 chars) so the drawer can show the real article / document. */
  raw_text?: string;
  source_url?: string | null;
  source_url_kind?: string;
  filename?: string | null;
  raw_download_url?: string;
  // on_prem only
  fields?: LooseRecord;
  s3_key?: string | null;
  version?: number | null;
  linked_neo4j_nodes?: LooseRecord[];
  matched_signals?: LooseRecord[];
  matched_opportunities?: LooseRecord[];
}

export interface TrendArticle {
  raw_id: string;
  title: string;
  source_url: string | null;
  source_url_kind?: string;
  /** First ~160 characters of the original article, shown in the Trending Words drill-down. */
  snippet?: string;
  source_id: string | null;
  channel: string | null;
  observed_at: string | null;
}

export interface TrendItem {
  term: string;
  category: "technology" | "market" | "policy" | string;
  buckets: string[];
  mention_count: number;
  recent_7d_count: number;
  momentum_pct: number;
  avg_relevance: number;
  signal_count: number;
  opportunity_count: number;
  is_registered_keyword: boolean;
  sample_articles: TrendArticle[];
}

export interface EmergingTerm {
  term: string;
  category?: string;
  buckets?: string[];
  mention_count?: number;
  recent_7d_count?: number;
  momentum_pct?: number;
  avg_relevance?: number;
  sample_articles?: TrendArticle[];
  [key: string]: unknown;
}

export interface TrendsResponse {
  items: TrendItem[];
  emerging_candidates: EmergingTerm[];
  category_totals: Record<string, number>;
  bucket_breakdown: Array<{ bucket: string; count: number }>;
  window_days: number;
}

export interface FusionNode {
  id: string;
  name?: string;
  labels?: string[];
  bucket?: string;
  origin?: string;
  data_origin?: string;
  degree?: number;
  [key: string]: unknown;
}

export interface FusionEdge {
  from_id: string;
  rel: string;
  to_id: string;
  evidence_ids?: string[];
  cross_domain?: boolean;
  [key: string]: unknown;
}

export interface FusionPath {
  path_id?: string;
  raw_id?: string;
  title?: string;
  source_url?: string | null;
  source_url_kind?: string;
  input_preview?: string;
  owner_name?: string | null;
  channel?: string | null;
  data_origin?: string | null;
  signal_id?: string;
  signal_type?: string;
  hops?: unknown[];
  on_prem_matches?: LooseRecord[];
  opportunity_id?: string;
  opportunity_title?: string;
  [key: string]: unknown;
}

export interface EnrichedOpportunity {
  opportunity_id: string;
  title: string;
  pipeline?: string;
  what_changed?: string;
  who?: string;
  why_now?: string;
  betimes_fit?: string;
  opportunity_type?: string;
  inference?: string;
  open_question?: string;
  urgency?: string;
  partners?: Array<{ name: string; why: string }>;
  source_url?: string | null;
  source_url_kind?: string;
  /** Snippet of the original input behind this opportunity (or the official reference for catalog items). */
  input_preview?: string;
  source_name?: string | null;
  source_title?: string | null;
  raw_id?: string | null;
  data_origin?: string | null;
  channel?: string | null;
  owner?: OwnerRef | null;
  lane?: string | null;
  evidence_ids?: string[];
  [key: string]: unknown;
}

export interface FusionSummary {
  online_assets: number;
  on_prem_assets: number;
  fused_entities: number;
  cross_domain_edges: number;
  active_signals: number;
  regulatory_deltas: number;
  opportunities_total: number;
  opportunities_by_type: Record<string, number>;
}

export interface FusionResponse {
  summary: FusionSummary;
  nodes: FusionNode[];
  edges: FusionEdge[];
  fusion_paths: FusionPath[];
  opportunities: EnrichedOpportunity[];
}

export interface SourceRow {
  source_id: string;
  name: string;
  status: string;
  provider?: string | null;
  bucket?: string | null;
  type?: string | null;
  url?: string | null;
  endpoint?: string | null;
  schedule_cron?: string | null;
  owner_id?: string | null;
  owner_name?: string | null;
  owner_email?: string | null;
  data_origin?: string | null;
  last_run_at?: string | null;
  record_count?: number | null;
  [key: string]: unknown;
}

export interface ConnectionRow {
  conn_id: string;
  name: string;
  type: string;
  provider: string;
  endpoint: string | null;
  status: string;
  daily_quota: number;
  api_key_once?: string | null;
  owner_id?: string | null;
  owner_name?: string | null;
  data_origin?: string | null;
}

const arr = <T>(v: T[] | null | undefined): T[] => (Array.isArray(v) ? v : []);
const n = (v: unknown, d = 0): number => (typeof v === "number" && Number.isFinite(v) ? v : d);
const s = (v: unknown, d = ""): string => (typeof v === "string" ? v : d);
const qs = (params: Record<string, string | number | undefined | null>): string => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "" && v !== "all") p.set(k, String(v));
  }
  const text = p.toString();
  return text ? `?${text}` : "";
};
const post = (body?: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body ?? {}) });

function normalizeOwner(o: Partial<DataOwnerWithStats>): DataOwnerWithStats {
  const st: Partial<OwnerStats> = o.stats ?? {};
  return {
    owner_id: s(o.owner_id),
    name: s(o.name, s(o.owner_id)),
    email: s(o.email),
    department: s(o.department),
    role_title: s(o.role_title),
    scope: (o.scope as OwnerScope) || "hybrid",
    owned_buckets: arr(o.owned_buckets),
    owned_internal_dbs: arr(o.owned_internal_dbs),
    sla_hours: n(o.sla_hours, 24),
    status: s(o.status, "active"),
    notes: s(o.notes),
    stats: {
      sources_count: n(st.sources_count),
      active_sources_count: n(st.active_sources_count),
      online_records_count: n(st.online_records_count),
      on_prem_records_count: n(st.on_prem_records_count),
      signals_count: n(st.signals_count),
      open_quarantine_count: n(st.open_quarantine_count),
      pending_requests_count: n(st.pending_requests_count),
      last_ingested_at: st.last_ingested_at ?? null,
      health: s(st.health, "unknown"),
    },
    assigned_sources: arr(o.assigned_sources),
  };
}

export async function fetchDataOwners(
  actor: AuthUser | null,
  filter: { scope?: string; status?: string } = {}
): Promise<DataOwnersResponse> {
  const r = await apiFetch<Partial<DataOwnersResponse>>(`/v1/data-owners${qs(filter)}`, actor);
  const items = arr(r.items).map(normalizeOwner);
  const sm: Partial<DataOwnerSummary> = r.summary ?? {};
  return {
    items,
    summary: {
      total_owners: n(sm.total_owners, items.length),
      active_owners: n(sm.active_owners, items.filter((i) => i.status === "active").length),
      unassigned_sources: n(sm.unassigned_sources),
      unassigned_assets: n(sm.unassigned_assets),
      open_quarantine: n(sm.open_quarantine),
      pending_requests: n(sm.pending_requests),
    },
  };
}

export const createDataOwner = (actor: AuthUser | null, body: DataOwnerInput) =>
  apiFetch<LooseRecord>("/v1/data-owners", actor, post(body));

export const updateDataOwner = (actor: AuthUser | null, ownerId: string, body: DataOwnerInput) =>
  apiFetch<LooseRecord>(`/v1/data-owners/${encodeURIComponent(ownerId)}`, actor, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const deactivateDataOwner = (actor: AuthUser | null, ownerId: string) =>
  apiFetch<LooseRecord>(`/v1/data-owners/${encodeURIComponent(ownerId)}`, actor, { method: "DELETE" });

export const assignToOwner = (
  actor: AuthUser | null,
  ownerId: string,
  target_type: AssignTargetType,
  target_ids: string[]
) => apiFetch<LooseRecord>(`/v1/data-owners/${encodeURIComponent(ownerId)}/assign`, actor, post({ target_type, target_ids }));

export const syncOwner = (actor: AuthUser | null, ownerId: string, source_ids?: string[]) =>
  apiFetch<{ owner_id: string; triggered_sources?: unknown; queued_jobs?: unknown }>(
    `/v1/data-owners/${encodeURIComponent(ownerId)}/actions/sync`,
    actor,
    post(source_ids && source_ids.length ? { source_ids } : {})
  );

export const reprocessOwner = (actor: AuthUser | null, ownerId: string, raw_ids?: string[], limit?: number) =>
  apiFetch<{ owner_id: string; requeued?: number }>(
    `/v1/data-owners/${encodeURIComponent(ownerId)}/actions/reprocess`,
    actor,
    post({ ...(raw_ids && raw_ids.length ? { raw_ids } : {}), ...(limit ? { limit } : {}) })
  );

const countOf = (v: unknown): number => (Array.isArray(v) ? v.length : n(v));

const facetValues = (items: unknown): string[] =>
  arr(items as unknown[])
    .map((x) => (typeof x === "string" ? x : s((x as LooseRecord)?.value)))
    .filter(Boolean);

const facetOwners = (items: unknown): OwnerRef[] =>
  arr(items as unknown[])
    .map((x) => {
      const rec = x as LooseRecord;
      const id = s(rec?.owner_id ?? rec?.value);
      const name = s(rec?.name ?? rec?.label, id);
      return id ? { owner_id: id, name } : null;
    })
    .filter((x): x is OwnerRef => x !== null);

export function normalizeAsset(a: Partial<DataAssetRow>): DataAssetRow {
  const raw = a as LooseRecord;
  const c: Partial<DataAssetRow["counts"]> = a.counts ?? {};
  const rawOrigin = a.data_origin ?? (raw.origin as string | undefined);
  const rawStages = a.stages_completed ?? (raw.stages as Record<string, boolean> | undefined) ?? {};
  const rawS3 = s(raw.s3_key);
  const minioKeys = arr(a.minio_keys).length > 0 ? arr(a.minio_keys) : rawS3 ? [rawS3] : [];
  const ownerId = s(raw.owner_id);
  const ownerName = s(raw.owner_name);
  const owner: OwnerRef | null =
    a.owner ?? (ownerId || ownerName ? { owner_id: ownerId || ownerName, name: ownerName || ownerId } : null);
  return {
    asset_kind: a.asset_kind === "on_prem" ? "on_prem" : "online",
    asset_id: s(a.asset_id),
    title: s(a.title, s(a.asset_id)),
    data_origin: rawOrigin === "on_prem" || a.asset_kind === "on_prem" ? "on_prem" : "online",
    ingestion_method: a.ingestion_method ?? null,
    channel: a.channel ?? null,
    provider: a.provider ?? null,
    source_id: a.source_id ?? null,
    source_name: a.source_name ?? null,
    source_url: a.source_url ?? null,
    source_url_kind: s(raw.source_url_kind, a.source_url ? "original" : "none"),
    input_preview: s(raw.input_preview),
    filename: a.filename ?? (s(raw.filename) || null),
    raw_url: s(raw.raw_url, `/api/v1/data-assets/${a.asset_kind === "on_prem" ? "on_prem" : "online"}/${s(a.asset_id)}/raw`),
    file_format: a.file_format ?? null,
    content_type: a.content_type ?? null,
    type: a.type ?? null,
    bucket: a.bucket ?? null,
    doc_version: a.doc_version ?? (typeof raw.version === "number" ? raw.version : null),
    supersedes_id: a.supersedes_id ?? null,
    cites_raw_id: a.cites_raw_id ?? null,
    owner,
    submitted_by: a.submitted_by ?? null,
    stage: a.stage ?? null,
    stages_completed: rawStages,
    relevance_score: a.relevance_score ?? null,
    keywords: arr(a.keywords),
    counts: {
      chunks: countOf(c.chunks),
      evidence: countOf(c.evidence),
      signals: countOf(c.signals),
      deltas: countOf(c.deltas),
      opportunities: countOf(c.opportunities),
      graph_nodes: countOf(c.graph_nodes) || (rawStages.graph ? 1 : 0),
    },
    minio_keys: minioKeys,
    published_at: a.published_at ?? null,
    observed_at: a.observed_at ?? null,
  };
}

export async function fetchDataAssets(actor: AuthUser | null, query: DataAssetQuery = {}): Promise<DataAssetsResponse> {
  const r = await apiFetch<Partial<DataAssetsResponse>>(
    `/v1/data-assets${qs({ limit: 60, offset: 0, ...(query as Record<string, string | number | undefined>) })}`,
    actor
  );
  const items = arr(r.items).map(normalizeAsset);
  const sm: Partial<DataAssetsSummary> = r.summary ?? {};
  const f = (r.facets ?? {}) as Record<string, unknown>;
  return {
    items,
    total: n(r.total, items.length),
    summary: {
      total_assets: n(sm.total_assets, items.length),
      online_assets: n(sm.online_assets),
      on_prem_assets: n(sm.on_prem_assets),
      with_url: n(sm.with_url),
      uploaded_files: n(sm.uploaded_files),
      fused_to_graph: n(sm.fused_to_graph),
      opportunities_linked: n(sm.opportunities_linked),
    },
    facets: {
      origins: facetValues(f.origins),
      channels: facetValues(f.channels),
      ingestion_methods: facetValues(f.ingestion_methods),
      types: facetValues(f.types),
      buckets: facetValues(f.buckets),
      formats: facetValues(f.formats),
      owners: facetOwners(f.owners),
    },
  };
}

export async function fetchLineage(actor: AuthUser | null, kind: AssetKind, id: string): Promise<LineageDetail> {
  const r = await apiFetch<Partial<LineageDetail>>(
    `/v1/data-assets/${kind}/${encodeURIComponent(id)}/lineage`,
    actor
  );
  return {
    ...r,
    asset: r.asset,
    payload: r.payload ?? null,
    raw_record: r.raw_record ?? null,
    chunks: arr(r.chunks),
    tagged: r.tagged ?? null,
    graph_nodes: arr(r.graph_nodes),
    graph_edges: arr(r.graph_edges),
    regulatory_deltas: arr(r.regulatory_deltas),
    signals: arr(r.signals),
    analysis_results: arr(r.analysis_results),
    opportunities: arr(r.opportunities),
    evidence_quotes: arr(r.evidence_quotes),
    obsidian_note: r.obsidian_note ?? null,
    jobs: arr(r.jobs),
    stages_completed: r.stages_completed ?? {},
  };
}

export const patchDataAsset = (
  actor: AuthUser | null,
  kind: AssetKind,
  id: string,
  body: { owner_id?: string | null; bucket?: string; data_origin?: string }
) =>
  apiFetch<LooseRecord>(`/v1/data-assets/${kind}/${encodeURIComponent(id)}`, actor, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export interface RawInput {
  asset_kind: AssetKind;
  asset_id: string;
  title: string;
  source_url: string | null;
  source_url_kind: string;
  filename: string | null;
  content_type: string | null;
  channel: string;
  provider: string;
  data_origin: string;
  owner_id: string | null;
  owner_name: string | null;
  observed_at: string | null;
  raw_text: string;
  s3_raw_key: string | null;
  has_binary_file: boolean;
  download_url: string;
}

/** The raw INPUT behind an output (readable text + clickable source + download link). */
export const fetchRawInput = (actor: AuthUser | null, kind: AssetKind, id: string) =>
  apiFetch<RawInput>(`/v1/data-assets/${kind}/${encodeURIComponent(id)}/raw`, actor);

/**
 * Download the original file (or its text rendition). A plain ``<a href>`` cannot send the Bearer token, so the
 * link keeps a real ``href`` for open-in-new-tab / copy-link and this helper does the authenticated download.
 */
export async function downloadRawInput(actor: AuthUser | null, kind: AssetKind, id: string, fallbackName = "original"): Promise<void> {
  const headers = new Headers();
  const session = getStoredSession();
  if (session?.token) headers.set("Authorization", `Bearer ${session.token}`);
  else if (actor) {
    headers.set("X-N2B-Actor", actor.email);
    headers.set("X-N2B-Role", actor.role);
  }
  const resp = await fetch(`${API_BASE}/v1/data-assets/${kind}/${encodeURIComponent(id)}/raw?download=1`, { headers });
  if (!resp.ok) throw new Error(`${resp.status} ${resp.statusText}`);
  const disposition = resp.headers.get("Content-Disposition") || "";
  const star = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
  const plain = /filename="?([^";]+)"?/i.exec(disposition);
  const name = star ? decodeURIComponent(star[1]) : plain ? plain[1] : fallbackName;
  const url = URL.createObjectURL(await resp.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export const reprocessAsset = (actor: AuthUser | null, rawId: string) =>
  apiFetch<LooseRecord>(`/v1/data-assets/online/${encodeURIComponent(rawId)}/reprocess`, actor, post({}));

export async function fetchTrends(
  actor: AuthUser | null,
  opts: { window_days?: number; category?: string; limit?: number } = {}
): Promise<TrendsResponse> {
  const r = await apiFetch<Partial<TrendsResponse>>(
    `/v1/intelligence/trends${qs({ window_days: opts.window_days ?? 30, category: opts.category ?? "all", limit: opts.limit ?? 30 })}`,
    actor
  );
  const rawBreakdown = r.bucket_breakdown as unknown;
  const bucket_breakdown = Array.isArray(rawBreakdown)
    ? rawBreakdown.map((b) => ({ bucket: s((b as LooseRecord)?.bucket), count: n((b as LooseRecord)?.count) }))
    : rawBreakdown && typeof rawBreakdown === "object"
      ? Object.entries(rawBreakdown as Record<string, unknown>).map(([bucket, count]) => ({ bucket, count: n(count) }))
      : [];
  return {
    items: arr(r.items).map((t) => ({
      ...t,
      term: s(t.term),
      category: t.category || "technology",
      buckets: arr(t.buckets),
      mention_count: n(t.mention_count),
      recent_7d_count: n(t.recent_7d_count),
      momentum_pct: n(t.momentum_pct),
      avg_relevance: n(t.avg_relevance),
      signal_count: n(t.signal_count),
      opportunity_count: n(t.opportunity_count),
      is_registered_keyword: Boolean(t.is_registered_keyword),
      sample_articles: arr(t.sample_articles),
    })),
    emerging_candidates: arr(r.emerging_candidates).map((e) => ({
      ...e,
      buckets: arr(e.buckets),
      sample_articles: arr(e.sample_articles),
    })),
    category_totals: r.category_totals ?? {},
    bucket_breakdown,
    window_days: n(r.window_days, opts.window_days ?? 30),
  };
}

export async function fetchFusion(
  actor: AuthUser | null,
  opts: { bucket?: string; origin?: string; q?: string; limit?: number } = {}
): Promise<FusionResponse> {
  const r = await apiFetch<Partial<FusionResponse>>(
    `/v1/intelligence/fusion${qs({ ...opts, limit: opts.limit ?? 80 })}`,
    actor
  );
  const sm: Partial<FusionSummary> = r.summary ?? {};
  return {
    summary: {
      online_assets: n(sm.online_assets),
      on_prem_assets: n(sm.on_prem_assets),
      fused_entities: n(sm.fused_entities),
      cross_domain_edges: n(sm.cross_domain_edges),
      active_signals: n(sm.active_signals),
      regulatory_deltas: n(sm.regulatory_deltas),
      opportunities_total: n(sm.opportunities_total),
      opportunities_by_type: sm.opportunities_by_type ?? {},
    },
    nodes: arr(r.nodes),
    edges: arr(r.edges).map((e) => ({
      ...e,
      cross_domain: Boolean(e.cross_domain ?? (e as LooseRecord).cross_boundary),
    })),
    fusion_paths: arr(r.fusion_paths).map((p) => {
      const rec = p as LooseRecord;
      const sig = (rec.signal as LooseRecord | undefined) ?? undefined;
      const graphHops = Array.isArray(rec.graph_hops) ? (rec.graph_hops as LooseRecord[]) : [];
      const internalRec = (rec.internal_record as LooseRecord | undefined) ?? undefined;
      const opp = (rec.opportunity as LooseRecord | undefined) ?? undefined;
      const hops =
        Array.isArray(p.hops) && p.hops.length > 0
          ? p.hops
          : graphHops.map((h) => `${s(h.from_name, s(h.from_id))} :${s(h.rel)} → ${s(h.to_name, s(h.to_id))}`);
      const on_prem_matches =
        Array.isArray(p.on_prem_matches) && p.on_prem_matches.length > 0
          ? p.on_prem_matches
          : internalRec
            ? [internalRec]
            : [];
      return {
        ...p,
        signal_id: p.signal_id || s(sig?.signal_id),
        signal_type: p.signal_type || s(sig?.signal_type),
        hops,
        on_prem_matches,
        opportunity_id: p.opportunity_id || s(opp?.opportunity_id),
        opportunity_title: p.opportunity_title || s(opp?.title),
      };
    }),
    opportunities: arr(r.opportunities).map((o) => {
      const rec = o as LooseRecord;
      const ownerId = s(rec.owner_id);
      const ownerName = s(rec.owner_name);
      return {
        ...o,
        source_title: o.source_title ?? (rec.raw_title as string | null | undefined) ?? null,
        owner: o.owner ?? (ownerId ? { owner_id: ownerId, name: ownerName || ownerId } : null),
        partners: arr(o.partners),
        evidence_ids: arr(o.evidence_ids),
      };
    }),
  };
}

export const fetchSources = (actor: AuthUser | null) => apiFetch<SourceRow[]>("/v1/sources", actor).then((r) => arr(r));

export const patchSource = (
  actor: AuthUser | null,
  sourceId: string,
  body: { owner_id?: string | null; schedule_cron?: string; bucket?: string; data_origin?: string; name?: string; status?: string }
) =>
  apiFetch<LooseRecord>(`/v1/sources/${encodeURIComponent(sourceId)}`, actor, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const fetchConnections = (actor: AuthUser | null) =>
  apiFetch<ConnectionRow[]>("/v1/connections", actor).then((r) => arr(r));

export const patchConnection = (
  actor: AuthUser | null,
  connId: string,
  body: { owner_id?: string | null; data_origin?: string; daily_quota?: number }
) =>
  apiFetch<LooseRecord>(`/v1/connections/${encodeURIComponent(connId)}`, actor, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const seedShowcase = (actor: AuthUser | null) =>
  apiFetch<LooseRecord>("/v1/demo/seed-showcase", actor, post({}));

export const addKeyword = (actor: AuthUser | null, term: string, bucket = "technology", synonyms: string[] = []) =>
  apiFetch<LooseRecord>("/v1/keywords", actor, post({ term, bucket, weight: 1.2, synonyms }));

/** Convenience: source-run trigger used from the owner workbench and the sources table. */
export const runCollector = (actor: AuthUser | null, sourceId: string) =>
  apiFetch<LooseRecord>("/v1/collector/run", actor, post({ source_id: sourceId }));

export function hostnameOf(url: string | null | undefined): string {
  if (!url) return "";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

export function shortTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("th-TH", { dateStyle: "short", timeStyle: "short" });
}
