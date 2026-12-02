import React, { useState } from "react";
import { Cable, Database, KeyRound, LayoutDashboard, ListTodo, LogOut, PanelLeftClose, PanelLeftOpen, Rocket } from "lucide-react";
import { AuthUser, RoleType } from "../api";

export type NavKey = "home" | "guide" | "connectors" | "keywords" | "explore" | "jobs";

const ITEMS: Array<{ key: NavKey; label: string; icon: React.ReactNode }> = [
  { key: "home", label: "หน้าหลัก", icon: <LayoutDashboard className="h-4 w-4" /> },
  { key: "guide", label: "เริ่มต้นเชื่อมข้อมูล", icon: <Rocket className="h-4 w-4" /> },
  { key: "connectors", label: "การเชื่อมต่อ", icon: <Cable className="h-4 w-4" /> },
  { key: "keywords", label: "คำสำคัญ", icon: <KeyRound className="h-4 w-4" /> },
  { key: "explore", label: "สำรวจข้อมูล", icon: <Database className="h-4 w-4" /> },
  { key: "jobs", label: "สถานะงาน", icon: <ListTodo className="h-4 w-4" /> },
];

const ROLE_BADGE: Record<RoleType, string> = {
  admin: "bg-blue-100 text-blue-800",
  user: "bg-emerald-100 text-emerald-800",
  viewer: "bg-slate-200 text-slate-800",
};

interface ShellProps {
  readonly user: AuthUser;
  readonly nav: NavKey;
  readonly onNav: (key: NavKey) => void;
  readonly onRole: (role: RoleType) => void;
  readonly onLogout: () => void;
  readonly children: React.ReactNode;
}

export function Shell({ user, nav, onNav, onRole, onLogout, children }: Readonly<ShellProps>) {
  const [collapsed, setCollapsed] = useState(false);
  const roleBadge =
    ROLE_BADGE[user.role];

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      <aside className={`${collapsed ? "w-16" : "w-60"} shrink-0 border-r border-slate-200 bg-white px-3 py-5 transition-all`}>
        <div className="mb-6 flex items-center justify-between gap-2 px-1">
          {!collapsed && (
            <div>
              <div className="text-sm font-bold">News-to-Biz</div>
              <div className="text-[11px] text-slate-500">นำเข้าและสำรวจข้อมูล</div>
            </div>
          )}
          <button type="button" className="rounded-md p-1 text-slate-500 hover:bg-slate-100" onClick={() => setCollapsed((v) => !v)} aria-label="ย่อเมนู">
            {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
        </div>
        <nav className="space-y-1">
          {ITEMS.map((item) => (
            <button
              key={item.key}
              type="button"
              data-testid={`nav-${item.key}`}
              onClick={() => onNav(item.key)}
              className={`flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium ${
                nav === item.key ? "bg-blue-50 text-blue-700" : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              {item.icon}
              {!collapsed && item.label}
            </button>
          ))}
        </nav>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-6 py-3">
          <div className="text-xs text-slate-500">ช่องทาง A–D → Step 1–7 → กราฟและฐานภายใน</div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold" data-testid="current-user-name">{user.display_name}</span>
            <span data-testid="current-user-role" className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${roleBadge}`}>{user.role}</span>
            {(["admin", "user", "viewer"] as RoleType[]).map((role) => (
              <button
                key={role}
                type="button"
                data-testid={`switch-role-${role}`}
                onClick={() => onRole(role)}
                className={`rounded-md px-2 py-1 text-[11px] font-semibold uppercase ${user.role === role ? "bg-slate-900 text-white" : "border border-slate-200 text-slate-600"}`}
              >
                {role}
              </button>
            ))}
            <button type="button" data-testid="logout-btn" onClick={onLogout} className="inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs">
              <LogOut className="h-3.5 w-3.5" /> ออก
            </button>
          </div>
        </header>
        <main className="flex-1 p-6">{children}</main>
      </div>
    </div>
  );
}
