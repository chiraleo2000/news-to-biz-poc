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
      const data = (await resp.json()) as { detail?: string; error?: string };
      msg = data.detail || data.error || msg;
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

export function jobStateBadgeClass(state: string): string {
  if (state === "stored") return "bg-emerald-100 text-emerald-700";
  if (state === "tagged") return "bg-indigo-100 text-indigo-700";
  if (state === "duplicate") return "bg-amber-100 text-amber-800";
  if (state === "fail") return "bg-rose-100 text-rose-700";
  return "bg-blue-100 text-blue-700";
}
