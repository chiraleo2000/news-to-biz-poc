import React from "react";
import { Activity, BookOpen, Bot, Building2, CheckSquare, Database, GitBranch, Home, KeyRound, Link2, LogOut, Newspaper, Plug, PlusCircle, Star, Users } from "lucide-react";
import { AuthUser } from "../api";

export type View = "home" | "news" | "topics" | "add" | "urls" | "review" | "sources" | "backoffice" | "mcp_keys" | "users" | "ai" | "pipeline" | "guide" | "connectors" | "jobs";

const ROLE_WORD: Record<string, string> = {
  admin: "ผู้ดูแลระบบ",
  user: "ผู้ใช้งาน (เจ้าของข้อมูล)",
  reviewer: "ผู้ตรวจข้อมูล",
  viewer: "ผู้ชม (ดูอย่างเดียว)",
};

export const NAV: { key: View; label: string; icon: React.ElementType; roles: string[] }[] = [
  { key: "home", label: "หน้าแรก", icon: Home, roles: ["viewer", "user", "reviewer", "admin"] },
  { key: "news", label: "คลังข่าว", icon: Newspaper, roles: ["viewer", "user", "reviewer", "admin"] },
  { key: "topics", label: "หัวข้อที่ติดตาม", icon: Star, roles: ["user", "reviewer", "admin"] },
  { key: "add", label: "เพิ่มข่าวหรือเอกสาร", icon: PlusCircle, roles: ["user", "reviewer", "admin"] },
  { key: "urls", label: "แหล่งจากลิงก์", icon: Link2, roles: ["user", "admin"] },
  { key: "review", label: "ตรวจข้อมูล", icon: CheckSquare, roles: ["reviewer", "admin"] },
  { key: "ai", label: "ผลสรุปของ AI", icon: Bot, roles: ["reviewer", "admin"] },
  { key: "sources", label: "แหล่งข่าวและการนำเข้า", icon: Database, roles: ["admin"] },
  { key: "backoffice", label: "ข้อมูลหลังบ้าน", icon: Building2, roles: ["admin"] },
  { key: "mcp_keys", label: "กุญแจเชื่อมต่อระบบ", icon: KeyRound, roles: ["admin"] },
  { key: "users", label: "ผู้ใช้ในระบบ", icon: Users, roles: ["admin"] },
  // ระบบนำเข้าข้อมูลตามแผน PoC (ช่องทาง A-D, Step 1-7, ปลายทาง 4 ฐาน)
  { key: "pipeline", label: "ระบบนำเข้า 4 ช่องทาง", icon: GitBranch, roles: ["admin"] },
  { key: "guide", label: "คู่มือเชื่อมข้อมูล", icon: BookOpen, roles: ["admin"] },
  { key: "connectors", label: "การเชื่อมต่อและแหล่งข้อมูล", icon: Plug, roles: ["admin"] },
  { key: "jobs", label: "สถานะงาน", icon: Activity, roles: ["admin"] },
];

export const Layout: React.FC<{
  user: AuthUser;
  view: View;
  onView: (v: View) => void;
  onLogout: () => void;
  badges?: Partial<Record<View, number>>;
  children: React.ReactNode;
}> = ({ user, view, onView, onLogout, badges = {}, children }) => {
  const items = NAV.filter((n) => n.roles.includes(user.role));
  return (
    <div className="flex min-h-screen bg-[#F6F7F9]">
      <aside className="sticky top-0 flex h-screen w-60 shrink-0 flex-col border-r border-slate-200 bg-white">
        <div className="px-5 pb-4 pt-5">
          <div className="text-[17px] font-semibold text-slate-900">ห้องข่าว News-to-Biz</div>
          <div className="mt-0.5 text-[12px] text-slate-500">ข่าว นโยบาย และกฎหมาย ในที่เดียว</div>
        </div>
        <nav className="flex-1 space-y-0.5 overflow-y-auto px-3">
          {items.map((n) => {
            const Icon = n.icon;
            const active = view === n.key;
            const count = badges[n.key];
            return (
              <button
                key={n.key}
                type="button"
                onClick={() => onView(n.key)}
                className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-[14px] ${
                  active ? "bg-[#EBF3FC] font-medium text-[#0F6CBD]" : "text-slate-700 hover:bg-slate-50"
                }`}
              >
                <Icon className="h-[18px] w-[18px]" />
                <span className="flex-1">{n.label}</span>
                {!!count && <span className="rounded-full bg-amber-100 px-2 text-[12px] font-medium text-amber-800">{count}</span>}
              </button>
            );
          })}
        </nav>
        <div className="border-t border-slate-200 px-4 py-3">
          <div className="text-[14px] font-medium text-slate-900">{user.display_name}</div>
          <div className="text-[12px] text-slate-500">{ROLE_WORD[user.role] || user.role}</div>
          <button type="button" onClick={onLogout} className="mt-2 inline-flex items-center gap-1.5 text-[13px] text-slate-600 hover:text-slate-900">
            <LogOut className="h-4 w-4" /> ออกจากระบบ
          </button>
        </div>
      </aside>
      <main className="min-w-0 flex-1">{children}</main>
    </div>
  );
};
