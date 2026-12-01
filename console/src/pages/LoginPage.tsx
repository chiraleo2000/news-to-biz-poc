import React, { useEffect, useState } from "react";
import { Eye, Layers, Lock, ShieldCheck, UserCheck } from "lucide-react";
import { AuthUser, DemoAccountInfo, RoleType, storeSession } from "../api";

interface LoginResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

export const LoginPage: React.FC<{ onAuthenticated: (user: AuthUser) => void }> = ({
  onAuthenticated,
}) => {
  const [email, setEmail] = useState("admin@betimes.local");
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
      if (!resp.ok) {
        const err = (await resp.json()) as { detail?: string };
        throw new Error(err.detail || "เข้าสู่ระบบไม่สำเร็จ");
      }
      const data = (await resp.json()) as LoginResponse;
      storeSession(data.access_token, data.user);
      onAuthenticated(data.user);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Login failed");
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
        throw new Error(err.detail || "Demo login failed");
      }
      const data = (await resp.json()) as LoginResponse;
      storeSession(data.access_token, data.user);
      onAuthenticated(data.user);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Demo login failed");
    } finally {
      setLoading(false);
    }
  };

  const renderRoleIcon = (role: RoleType) => {
    if (role === "admin") return <ShieldCheck className="h-5 w-5 text-blue-600" />;
    if (role === "user") return <UserCheck className="h-5 w-5 text-emerald-600" />;
    return <Eye className="h-5 w-5 text-slate-600" />;
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-100 via-blue-50 to-slate-100 p-6">
      <div className="grid w-full max-w-5xl gap-8 lg:grid-cols-5">
        {/* Left: Brand & Password Form */}
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm lg:col-span-2">
          <div className="mb-6 flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-600 text-white">
              <Layers className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-slate-900">News-to-Biz</h1>
              <p className="text-xs text-slate-500">Data Intake & Discovery Pipeline PoC</p>
            </div>
          </div>

          <h2 className="mb-1 text-base font-semibold text-slate-900">เข้าสู่ระบบด้วยอีเมล</h2>
          <p className="mb-5 text-xs text-slate-500">ใช้ JWT Authentication จริง พร้อมบันทึก Audit Log ทุกสิทธิ์</p>

          {error && (
            <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {error}
            </div>
          )}

          <form onSubmit={(e) => void handlePasswordLogin(e)} className="space-y-4">
            <div>
              <label htmlFor="login-email" className="mb-1 block text-xs font-medium text-slate-700">
                อีเมล (Email)
              </label>
              <input
                id="login-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="login-password" className="mb-1 block text-xs font-medium text-slate-700">
                รหัสผ่าน (Password)
              </label>
              <input
                id="login-password"
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="กรอกรหัสผ่านหรือคลิก Demo ด้านขวา"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <button
              type="submit"
              disabled={loading}
              data-testid="login-submit-btn"
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Lock className="h-4 w-4" />
              เข้าสู่ระบบ
            </button>
          </form>
        </div>

        {/* Right: Quick Demo Accounts */}
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm lg:col-span-3">
          <h2 className="text-lg font-bold text-slate-900">
            บัญชีทดลองใช้งาน (Demo Accounts · Admin / User / Viewer)
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            คลิกเลือกบทบาทตามแผนผัง Dataflow v16 เพื่อทดสอบสิทธิ์การทำงานจริงแบบไม่ต้องพิมพ์รหัสผ่าน
          </p>

          <div className="mt-5 space-y-3" data-testid="demo-accounts-list">
            {demoAccounts.map((acc) => (
              <div
                key={acc.role}
                className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4"
              >
                <div className="max-w-md space-y-1">
                  <div className="flex items-center gap-2">
                    {renderRoleIcon(acc.role)}
                    <span className="font-semibold text-slate-900">{acc.display_name}</span>
                    <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-bold uppercase text-slate-700 border border-slate-200">
                      {acc.role}
                    </span>
                  </div>
                  <div className="font-mono text-xs text-slate-500">{acc.email}</div>
                  <p className="text-xs text-slate-600">{acc.summary}</p>
                </div>

                <button
                  type="button"
                  disabled={loading}
                  data-testid={`demo-login-${acc.role}`}
                  onClick={() => void handleDemoLogin(acc.role)}
                  className="rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-blue-700 disabled:opacity-50"
                >
                  เข้าใช้งานเป็น {acc.role.toUpperCase()}
                </button>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
