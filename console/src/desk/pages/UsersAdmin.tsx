import React, { useCallback, useEffect, useState } from "react";
import { UserPlus } from "lucide-react";
import { AuthUser, RoleType, apiFetch } from "../../api";
import { Card, Empty, ErrorNote, Loading, Page } from "../ui";

interface AccountRow {
  user_id: string;
  email: string;
  display_name: string;
  role: RoleType;
  is_active: boolean;
  account_status: string;
}

const ROLE_OPTIONS: { value: RoleType; label: string; short: string }[] = [
  { value: "user", label: "เจ้าของข้อมูล — อัปโหลดไฟล์ เพิ่มหัวข้อ ขอแหล่งจากลิงก์", short: "เจ้าของข้อมูล" },
  { value: "reviewer", label: "ผู้ตรวจข้อมูล", short: "ผู้ตรวจข้อมูล" },
  { value: "viewer", label: "ผู้ชม (ดูอย่างเดียว)", short: "ผู้ชม" },
  { value: "admin", label: "ผู้ดูแลระบบ", short: "ผู้ดูแลระบบ" },
];

function accountStatusView(row: AccountRow): { text: string; tone: string } {
  if (row.account_status === "pending") {
    return { text: "รออนุมัติ", tone: "bg-amber-50 text-amber-800 border-amber-200" };
  }
  if (row.account_status === "rejected") {
    return { text: "ไม่อนุมัติ", tone: "bg-rose-50 text-rose-800 border-rose-200" };
  }
  if (!row.is_active) {
    return { text: "ปิดใช้งาน", tone: "bg-slate-100 text-slate-600 border-slate-300" };
  }
  return { text: "ใช้งานได้", tone: "bg-emerald-50 text-emerald-800 border-emerald-200" };
}

export const UsersAdminPage: React.FC<{ user: AuthUser; onToast: (t: string) => void }> = ({ user, onToast }) => {
  const [rows, setRows] = useState<AccountRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<RoleType>("user");
  const [busy, setBusy] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [choices, setChoices] = useState<Record<string, RoleType>>({});

  const load = useCallback(() => {
    apiFetch<AccountRow[]>("/v1/auth/users", user)
      .then(setRows)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "โหลดรายชื่อไม่ได้"));
  }, [user]);
  useEffect(load, [load]);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const cleanName = name.trim();
    const cleanEmail = email.trim();
    if (!cleanName || !cleanEmail) {
      setError("กรอกชื่อและอีเมลให้ครบ");
      return;
    }
    if (password.length < 8) {
      setError("รหัสผ่านต้องยาวอย่างน้อย 8 ตัวอักษร");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await apiFetch("/v1/auth/users", user, {
        method: "POST",
        body: JSON.stringify({ display_name: cleanName, email: cleanEmail, password, role }),
      });
      onToast(role === "user" ? "สร้างเจ้าของข้อมูลแล้ว เข้าใช้งานได้ทันที" : "สร้างผู้ใช้แล้ว เข้าใช้งานได้ทันที");
      setName("");
      setEmail("");
      setPassword("");
      setRole("user");
      setOpen(false);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "สร้างผู้ใช้ไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  const decide = async (row: AccountRow, action: "approve" | "reject") => {
    if (busyId) return;
    setBusyId(row.user_id);
    setError(null);
    try {
      if (action === "approve") {
        const chosen = choices[row.user_id] || "user";
        await apiFetch(`/v1/auth/users/${row.user_id}/approve`, user, {
          method: "POST",
          body: JSON.stringify({ role: chosen }),
        });
        onToast(chosen === "user" ? "อนุมัติแล้ว ผู้ใช้เป็นเจ้าของข้อมูล" : "อนุมัติผู้ใช้แล้ว");
      } else {
        await apiFetch(`/v1/auth/users/${row.user_id}/reject`, user, { method: "POST" });
        onToast("ปฏิเสธคำขอแล้ว");
      }
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "บันทึกไม่สำเร็จ");
    } finally {
      setBusyId(null);
    }
  };

  const updateAccount = async (row: AccountRow, patch: { role?: RoleType; is_active?: boolean }, toastMsg: string) => {
    if (busyId) return;
    setBusyId(row.user_id);
    setError(null);
    try {
      await apiFetch(`/v1/auth/users/${row.user_id}`, user, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      onToast(toastMsg);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "อัปเดตบัญชีไม่สำเร็จ");
    } finally {
      setBusyId(null);
    }
  };

  const pending = (rows || []).filter((r) => r.account_status === "pending");

  return (
    <Page
      title="ผู้ใช้ในระบบ"
      hint="อนุมัติคนที่สมัครเข้ามา เพิ่มผู้ใช้ใหม่ หรือปรับสิทธิ์และการเปิดใช้งาน"
      actions={
        <button type="button" className="f-btn-primary" data-testid="admin-add-user" onClick={() => setOpen((v) => !v)}>
          <UserPlus className="h-4 w-4" /> เพิ่มผู้ใช้ใหม่
        </button>
      }
    >
      <ErrorNote text={error} />
      {open && (
        <Card className="mb-5 p-5">
          <h2 className="text-[16px] font-semibold text-slate-900">เพิ่มผู้ใช้และเปิดใช้ทันที</h2>
          <p className="mt-1 text-[13px] text-slate-500">ไม่ต้องรออนุมัติซ้ำ ค่าเริ่มต้นคือเจ้าของข้อมูล</p>
          <form className="mt-4 grid gap-3 md:grid-cols-2" onSubmit={(e) => void create(e)} data-testid="admin-create-user-form">
            <label className="block text-[13px] text-slate-700">
              <span>ชื่อที่แสดง</span>
              <input className="f-input mt-1" required value={name} onChange={(e) => setName(e.target.value)} placeholder="เช่น สมหญิง ใจดี" />
            </label>
            <label className="block text-[13px] text-slate-700">
              <span>อีเมล</span>
              <input className="f-input mt-1" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@company.com" />
            </label>
            <label className="block text-[13px] text-slate-700">
              <span>รหัสผ่านชั่วคราว (อย่างน้อย 8 ตัวอักษร)</span>
              <input className="f-input mt-1" type="password" required minLength={8} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            <label className="block text-[13px] text-slate-700">
              <span>บทบาท</span>
              <select className="f-select mt-1 block w-full" value={role} onChange={(e) => setRole(e.target.value as RoleType)}>
                {ROLE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
            </label>
            <div className="flex flex-wrap gap-2 md:col-span-2">
              <button type="submit" className="f-btn-primary" disabled={busy}>{busy ? "กำลังสร้าง…" : "สร้างและเปิดใช้งานทันที"}</button>
              <button type="button" className="f-btn" disabled={busy} onClick={() => setOpen(false)}>ยกเลิก</button>
            </div>
          </form>
        </Card>
      )}

      <h2 className="mb-2 text-[16px] font-semibold text-slate-900">รออนุมัติ</h2>
      {!rows && <Loading />}
      {rows && pending.length === 0 && <Empty title="ไม่มีคำขอที่รออนุมัติ" hint="เมื่อมีคนสมัครจากหน้าเข้าสู่ระบบ ชื่อจะมาแสดงที่นี่" />}
      {pending.length > 0 && (
        <Card className="mb-6">
          {pending.map((row) => (
            <div key={row.user_id} className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3 last:border-b-0" data-testid={`pending-${row.email}`}>
              <div>
                <div className="text-[14px] font-medium text-slate-900">{row.display_name}</div>
                <div className="text-[13px] text-slate-500">{row.email}</div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label={`บทบาทของ ${row.display_name}`}
                  className="f-select"
                  disabled={busyId === row.user_id}
                  value={choices[row.user_id] || "user"}
                  onChange={(e) => setChoices((prev) => ({ ...prev, [row.user_id]: e.target.value as RoleType }))}
                >
                  {ROLE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.short}</option>
                  ))}
                </select>
                <button type="button" className="f-btn-primary" disabled={busyId === row.user_id} data-testid={`approve-${row.email}`} onClick={() => void decide(row, "approve")}>อนุมัติ</button>
                <button type="button" className="f-btn" disabled={busyId === row.user_id} data-testid={`reject-${row.email}`} onClick={() => void decide(row, "reject")}>ปฏิเสธ</button>
              </div>
            </div>
          ))}
        </Card>
      )}

      <h2 className="mb-2 mt-6 text-[16px] font-semibold text-slate-900">ทุกบัญชี</h2>
      {rows?.length === 0 && <Empty title="ยังไม่มีผู้ใช้" />}
      {!!rows?.length && (
        <Card>
          {rows.map((row) => {
            const statusView = accountStatusView(row);
            const isSelf = row.user_id === user.user_id;
            const canManage = !isSelf && row.account_status !== "pending";
            return (
              <div key={row.user_id} className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3 last:border-b-0" data-testid={`account-row-${row.email}`}>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[14px] font-medium text-slate-900">{row.display_name}</span>
                    {isSelf && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600">บัญชีของคุณ</span>}
                    <span className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${statusView.tone}`}>{statusView.text}</span>
                  </div>
                  <div className="text-[13px] text-slate-500">{row.email}</div>
                </div>
                {canManage ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      aria-label={`เปลี่ยนบทบาทของ ${row.display_name}`}
                      className="f-select"
                      disabled={busyId === row.user_id}
                      data-testid={`role-select-${row.email}`}
                      value={row.role}
                      onChange={(e) => void updateAccount(row, { role: e.target.value as RoleType }, "เปลี่ยนบทบาทแล้ว")}
                    >
                      {ROLE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>{opt.short}</option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="f-btn"
                      disabled={busyId === row.user_id}
                      data-testid={`toggle-active-${row.email}`}
                      onClick={() =>
                        void updateAccount(
                          row,
                          { is_active: !row.is_active },
                          row.is_active ? "ปิดใช้งานบัญชีแล้ว" : "เปิดใช้งานบัญชีแล้ว"
                        )
                      }
                    >
                      {row.is_active ? "ปิดใช้งาน" : "เปิดใช้งาน"}
                    </button>
                  </div>
                ) : (
                  <div className="text-[13px] text-slate-600">
                    {ROLE_OPTIONS.find((opt) => opt.value === row.role)?.short || row.role}
                  </div>
                )}
              </div>
            );
          })}
        </Card>
      )}
    </Page>
  );
};
