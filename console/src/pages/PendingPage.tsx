import React from "react";
import { Clock3, Newspaper } from "lucide-react";

function pendingQuery(): { email: string; note: string } {
  const raw = window.location.hash.replace(/^#/, "");
  const query = raw.includes("?") ? raw.slice(raw.indexOf("?") + 1) : "";
  const params = new URLSearchParams(query);
  return {
    email: params.get("email") || "",
    note: params.get("note") || "สร้างบัญชีแล้ว กำลังรอผู้ดูแลระบบอนุมัติ",
  };
}

export const PendingPage: React.FC = () => {
  const { email, note } = pendingQuery();
  return (
    <div className="flex min-h-screen items-center justify-center bg-[#F6F7F9] p-6">
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-8" data-testid="pending-screen">
        <div className="mb-5 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-100 text-amber-800">
            <Clock3 className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-semibold text-slate-900">รอผู้ดูแลระบบอนุมัติ</h1>
            <p className="text-[13px] text-slate-500">บัญชียังเข้าห้องข่าวไม่ได้</p>
          </div>
        </div>
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-[14px] leading-relaxed text-amber-950">
          {note}
        </div>
        {email && (
          <p className="mt-4 text-[14px] text-slate-700">
            อีเมลที่สมัคร: <span className="font-medium">{email}</span>
          </p>
        )}
        <ol className="mt-4 list-decimal space-y-1 pl-5 text-[13px] leading-relaxed text-slate-600">
          <li>ผู้ดูแลระบบจะเห็นคำขอในเมนูผู้ใช้ในระบบ</li>
          <li>เมื่อได้รับอนุมัติ ให้กลับมาเข้าสู่ระบบด้วยอีเมลและรหัสผ่านเดิม</li>
          <li>จากนั้นอัปโหลดไฟล์ เพิ่มหัวข้อ และขอเพิ่มแหล่งจากลิงก์ได้ในฐานะเจ้าของข้อมูล</li>
        </ol>
        <a href="#/login" className="f-btn-primary mt-6 w-full">
          <Newspaper className="h-4 w-4" /> กลับไปหน้าเข้าสู่ระบบ
        </a>
      </div>
    </div>
  );
};
