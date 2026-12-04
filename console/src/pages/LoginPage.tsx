import React, { useEffect, useState } from "react";
import { ClipboardCheck, Eye, Lock, Newspaper, ShieldCheck, UserCheck } from "lucide-react";
import { AuthUser, DemoAccountInfo, RoleType, storeSession } from "../api";

interface LoginResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

export const LoginPage: React.FC<{ onAuthenticated: (user: AuthUser) => void }> = ({
  onAuthenticated,
}) => {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [demoAccounts, setDemoAccounts] = useState<DemoAccountInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const loadAccounts = async () => {
      try {
        const resp = await fetch("/api/v1/auth/demo-accounts");
        if (resp.ok) {
          const body = (await resp.json()) as { enabled: boolean; accounts: DemoAccountInfo[] };
          if (body.enabled) {
            setDemoAccounts(body.accounts);
          }
        }
      } catch {
        // ignore if server still warming
      }
    };
    void loadAccounts();
  }, []);

  const handlePasswordLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      const body = (await resp.json()) as { detail?: unknown } & Partial<LoginResponse>;
      if (!resp.ok) {
        const detail = body.detail;
        if (detail && typeof detail === "object") {
          const hold = detail as { code?: string; message?: string };
          if (hold.code === "pending_approval") {
            const note = hold.message || "";
            window.location.hash = `#/pending?email=${encodeURIComponent(email.trim())}&note=${encodeURIComponent(note)}`;
            return;
          }
          throw new Error(hold.message || "เข้าสู่ระบบไม่สำเร็จ");
        }
        throw new Error(typeof detail === "string" ? detail : "อีเมลหรือรหัสผ่านไม่ถูกต้อง");
      }
      if (!body.access_token || !body.user) throw new Error("เข้าสู่ระบบไม่สำเร็จ");
      storeSession(body.access_token, body.user);
      onAuthenticated(body.user);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "เข้าสู่ระบบไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  };

  const handleDemoLogin = async (role: RoleType) => {
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch("/api/v1/auth/demo-login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role }),
      });
      if (!resp.ok) {
        const err = (await resp.json()) as { detail?: string };
        throw new Error(err.detail || "เข้าสู่ระบบไม่สำเร็จ");
      }
      const data = (await resp.json()) as LoginResponse;
      storeSession(data.access_token, data.user);
      onAuthenticated(data.user);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "เข้าสู่ระบบไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  };

  const renderRoleIcon = (role: RoleType) => {
    if (role === "admin") return <ShieldCheck className="h-5 w-5 text-[#0F6CBD]" />;
    if (role === "reviewer") return <ClipboardCheck className="h-5 w-5 text-amber-600" />;
    if (role === "user") return <UserCheck className="h-5 w-5 text-emerald-600" />;
    return <Eye className="h-5 w-5 text-slate-600" />;
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#F6F7F9] p-6">
      <div className="grid w-full max-w-5xl gap-6 lg:grid-cols-5">
        <div className="rounded-2xl border border-slate-200 bg-white p-8 lg:col-span-2">
          <div className="mb-6 flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#0F6CBD] text-white">
              <Newspaper className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-xl font-semibold text-slate-900">ห้องข่าว News-to-Biz</h1>
              <p className="text-[13px] text-slate-500">ข่าว นโยบาย และกฎหมาย ในที่เดียว</p>
            </div>
          </div>
          <h2 className="mb-1 text-[15px] font-semibold text-slate-900">เข้าสู่ระบบ</h2>
          <p className="mb-4 text-[13px] text-slate-500">ใช้อีเมลและรหัสผ่านที่ได้รับอนุมัติแล้ว</p>
          {error && <div data-testid="login-error" className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[13px] text-rose-800">{error}</div>}
          <form onSubmit={(e) => void handlePasswordLogin(e)} className="space-y-4">
            <div>
              <label htmlFor="login-email" className="mb-1 block text-[13px] text-slate-700">อีเมล</label>
              <input id="login-email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} className="f-input !py-2" placeholder="name@company.com" />
            </div>
            <div>
              <label htmlFor="login-password" className="mb-1 block text-[13px] text-slate-700">รหัสผ่าน</label>
              <input id="login-password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} className="f-input !py-2" />
            </div>
            <button type="submit" disabled={loading} data-testid="login-submit-btn" className="f-btn-primary w-full !py-2.5">
              <Lock className="h-4 w-4" /> {loading ? "กำลังเข้าสู่ระบบ…" : "เข้าสู่ระบบ"}
            </button>
          </form>
          <p className="mt-4 text-center text-[13px] text-slate-600">
            ยังไม่มีบัญชี?{" "}
            <a href="#/register" className="font-medium text-[#0F6CBD] hover:underline" data-testid="register-link">สมัครใช้งาน</a>
          </p>
          <p className="mt-1 text-center text-[12px] text-slate-500">หลังสมัคร ผู้ดูแลระบบต้องอนุมัติก่อน จึงจะเข้าห้องข่าวได้</p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-8 lg:col-span-3">
          <h2 className="text-[16px] font-semibold text-slate-900">ทดลองใช้งานตามหน้าที่</h2>
          <p className="mt-1 text-[13px] text-slate-500">เลือกบทบาทเพื่อดูว่าแต่ละคนใช้งานอะไรได้บ้าง</p>
          <div className="mt-5 space-y-3" data-testid="demo-accounts-list">
            {demoAccounts.map((acc) => (
              <div key={acc.role} className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 p-4">
                <div className="max-w-md">
                  <div className="flex items-center gap-2">
                    {renderRoleIcon(acc.role)}
                    <span className="text-[15px] font-medium text-slate-900">{acc.display_name}</span>
                  </div>
                  <p className="mt-1 text-[13px] text-slate-600">{acc.summary}</p>
                </div>
                <button type="button" disabled={loading} data-testid={`demo-login-${acc.role}`} onClick={() => void handleDemoLogin(acc.role)} className="f-btn-primary">
                  เข้าใช้งาน
                </button>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
