import React, { useState } from "react";
import { Newspaper, UserPlus } from "lucide-react";

export const RegisterPage: React.FC = () => {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (loading) return;
    const cleanName = name.trim();
    const cleanEmail = email.trim();
    if (!cleanName) {
      setError("กรอกชื่อที่แสดง");
      return;
    }
    if (password.length < 8) {
      setError("รหัสผ่านต้องยาวอย่างน้อย 8 ตัวอักษร");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch("/api/v1/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ display_name: cleanName, email: cleanEmail, password }),
      });
      const body = (await resp.json()) as { detail?: unknown; message?: string };
      if (!resp.ok) {
        const detail = body.detail;
        let message = "สมัครไม่สำเร็จ ตรวจชื่อ อีเมล และรหัสผ่านอีกครั้ง";
        if (typeof detail === "string") message = detail;
        else if (detail && typeof detail === "object" && !Array.isArray(detail)) {
          const msg = (detail as { message?: unknown }).message;
          if (typeof msg === "string" && msg) message = msg;
        }
        throw new Error(message);
      }
      const note = body.message || "สร้างบัญชีแล้ว กำลังรอผู้ดูแลระบบอนุมัติ";
      window.location.hash = `#/pending?email=${encodeURIComponent(cleanEmail)}&note=${encodeURIComponent(note)}`;
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "สมัครไม่สำเร็จ");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#F6F7F9] p-6">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#0F6CBD] text-white">
            <Newspaper className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-semibold text-slate-900">สมัครใช้งาน</h1>
            <p className="text-[13px] text-slate-500">สร้างบัญชีเจ้าของข้อมูล</p>
          </div>
        </div>
        <p className="mb-4 text-[13px] leading-relaxed text-slate-600">
          กรอกชื่อ อีเมล และรหัสผ่าน หลังสมัครแล้วให้รอผู้ดูแลระบบอนุมัติ จึงจะอัปโหลดไฟล์ เพิ่มหัวข้อ และขอเพิ่มแหล่งจากลิงก์ได้
        </p>
        {error && <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[13px] text-rose-800">{error}</div>}
        <form onSubmit={(e) => void submit(e)} className="space-y-4" data-testid="register-form">
          <div>
            <label htmlFor="register-name" className="mb-1 block text-[13px] text-slate-700">ชื่อที่แสดง</label>
            <input id="register-name" required value={name} onChange={(e) => setName(e.target.value)} className="f-input !py-2" placeholder="เช่น สมหญิง ใจดี" />
          </div>
          <div>
            <label htmlFor="register-email" className="mb-1 block text-[13px] text-slate-700">อีเมล (ใช้เข้าสู่ระบบ)</label>
            <input id="register-email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} className="f-input !py-2" placeholder="name@company.com" />
          </div>
          <div>
            <label htmlFor="register-password" className="mb-1 block text-[13px] text-slate-700">รหัสผ่าน (อย่างน้อย 8 ตัวอักษร)</label>
            <input id="register-password" type="password" autoComplete="new-password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} className="f-input !py-2" />
          </div>
          <button type="submit" disabled={loading} data-testid="register-submit" className="f-btn-primary w-full !py-2.5">
            <UserPlus className="h-4 w-4" /> {loading ? "กำลังสมัคร…" : "สมัครใช้งาน"}
          </button>
        </form>
        <p className="mt-4 text-center text-[13px] text-slate-600">
          มีบัญชีแล้ว? <a href="#/login" data-testid="register-back-login" className="font-medium text-[#0F6CBD] hover:underline">กลับไปเข้าสู่ระบบ</a>
        </p>
      </div>
    </div>
  );
};
