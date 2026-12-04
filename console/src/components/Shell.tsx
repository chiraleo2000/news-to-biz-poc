import React, { useEffect, useState } from "react";
import {
  Cable,
  ChevronRight,
  Database,
  GitMerge,
  KeyRound,
  LayoutDashboard,
  Layers,
  ListTodo,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  Rocket,
  Target,
  TrendingUp,
  UserCog,
} from "lucide-react";
import { AuthUser, RoleType, apiFetch } from "../api";
import { EXPLORE_TAB_TH } from "../constants";
import { ExploreTabKey, NavKey, useStudio } from "./StudioContext";

export type { NavKey } from "./StudioContext";

interface NavItem {
  /** data-testid is `nav-${testKey}`; the page-level ones keep their original keys. */
  testKey: string;
  nav: NavKey;
  label: string;
  icon: React.ReactNode;
  explore?: ExploreTabKey;
}

interface NavGroup {
  id: string;
  /** Plain Thai name of the role. */
  title: string;
  /** Tiny English role tag. */
  tag?: string;
  items: NavItem[];
}

/** The closed loop of five data-management roles, in the order data travels through them. */
const GROUPS: NavGroup[] = [
  {
    id: "overview",
    title: "ภาพรวม",
    items: [
      { testKey: "home", nav: "home", label: "ภาพรวมวงจรข้อมูล", icon: <LayoutDashboard className="h-4 w-4" /> },
      { testKey: "guide", nav: "guide", label: "เริ่มต้นเชื่อมข้อมูล", icon: <Rocket className="h-4 w-4" /> },
    ],
  },
  {
    id: "admin",
    title: "1 · นำข้อมูลเข้า",
    tag: "Data Admin",
    items: [{ testKey: "connectors", nav: "connectors", label: "แหล่งข้อมูลและการเชื่อมต่อ", icon: <Cable className="h-4 w-4" /> }],
  },
  {
    id: "steward",
    title: "2 · ดูแลคุณภาพ",
    tag: "Data Steward",
    items: [
      { testKey: "owners", nav: "owners", label: "เจ้าของและคุณภาพข้อมูล", icon: <UserCog className="h-4 w-4" /> },
      { testKey: "keywords", nav: "keywords", label: "คำสำคัญและความหมาย", icon: <KeyRound className="h-4 w-4" /> },
    ],
  },
  {
    id: "analyst",
    title: "3 · ค้นหาและตรวจสอบ",
    tag: "Data Analyst",
    items: [{ testKey: "explore", nav: "explore", label: EXPLORE_TAB_TH.assets, icon: <Database className="h-4 w-4" />, explore: "assets" }],
  },
  {
    id: "scientist",
    title: "4 · หาแนวโน้ม",
    tag: "Data Scientist",
    items: [
      { testKey: "explore-trends", nav: "explore", label: EXPLORE_TAB_TH.trends, icon: <TrendingUp className="h-4 w-4" />, explore: "trends" },
      { testKey: "explore-graph", nav: "explore", label: EXPLORE_TAB_TH.graph, icon: <GitMerge className="h-4 w-4" />, explore: "graph" },
    ],
  },
  {
    id: "visualize",
    title: "5 · นำเสนอผล",
    tag: "Data Visualize",
    items: [
      { testKey: "explore-signals", nav: "explore", label: EXPLORE_TAB_TH.signals, icon: <Target className="h-4 w-4" />, explore: "signals" },
      { testKey: "jobs", nav: "jobs", label: "ติดตามและตรวจสอบย้อนหลัง", icon: <ListTodo className="h-4 w-4" /> },
    ],
  },
];

const ROLE_BADGE: Record<RoleType, string> = {
  admin: "border-[#B4D6FA] bg-[#EBF3FC] text-[#0F6CBD]",
  user: "border-[#A7D7B9] bg-[#E6F4EA] text-[#107C41]",
  reviewer: "border-[#F5D08A] bg-[#FFF4CE] text-[#8A5100]",
  viewer: "border-[#E1E4E8] bg-[#F0F2F5] text-[#424242]",
};

const ROLE_VIEW_TH: Record<RoleType, string> = { admin: "ผู้ดูแล", user: "ผู้ใช้งาน", reviewer: "ผู้ตรวจข้อมูล", viewer: "ดูอย่างเดียว" };

interface ShellProps {
  readonly user: AuthUser;
  readonly nav: NavKey;
  readonly onNav: (key: NavKey) => void;
  readonly onRole: (role: RoleType) => void;
  readonly onLogout: () => void;
  readonly crumb?: string | null;
  readonly children: React.ReactNode;
}

type Live = "checking" | "healthy" | "degraded" | "offline";

export function Shell({ user, nav, onNav, onRole, onLogout, crumb, children }: Readonly<ShellProps>) {
  const [collapsed, setCollapsed] = useState(false);
  const [live, setLive] = useState<Live>("checking");
  const { openExplore } = useStudio();

  useEffect(() => {
    let alive = true;
    const probe = async () => {
      try {
        const r = await apiFetch<{ services?: Record<string, boolean> }>("/v1/dashboard/summary", user);
        const vals = Object.values(r.services ?? {});
        if (!alive) return;
        setLive(vals.length === 0 || vals.every(Boolean) ? "healthy" : "degraded");
      } catch {
        if (alive) setLive("offline");
      }
    };
    void probe();
    const t = setInterval(() => void probe(), 30_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [user]);

  const isActive = (it: NavItem): boolean => {
    if (nav !== it.nav) return false;
    if (!it.explore) return true;
    if (!crumb) return it.explore === "assets";
    return crumb === EXPLORE_TAB_TH[it.explore];
  };

  const group = GROUPS.find((g) => g.items.some(isActive));
  const item = group?.items.find(isActive);

  const liveMeta: Record<Live, { dot: string; text: string; hint: string }> = {
    checking: { dot: "bg-slate-300", text: "กำลังตรวจสอบระบบ", hint: "กำลังตรวจสอบสถานะ" },
    healthy: { dot: "bg-[#107C41]", text: "ระบบทำงานอัตโนมัติ", hint: "ตัวดึงข่าว การคัดกรอง กราฟ และการวิเคราะห์ทำงานต่อเนื่อง ไม่ต้องกดสั่ง" },
    degraded: { dot: "bg-[#C47F00]", text: "ระบบทำงานอัตโนมัติ · บางส่วนช้า", hint: "บางบริการยังไม่พร้อม ระบบจะลองใหม่เอง" },
    offline: { dot: "bg-[#C50F1F]", text: "เชื่อมต่อระบบไม่ได้", hint: "ติดต่อผู้ดูแลระบบ" },
  };

  return (
    <div className="flex min-h-screen bg-canvas text-slate-900">
      <aside
        data-testid="studio-rail"
        className={`${collapsed ? "w-16" : "w-[252px]"} sticky top-0 flex h-screen shrink-0 flex-col border-r border-line bg-rail transition-[width] duration-150`}
      >
        <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-line px-3">
          <div className="flex min-w-0 items-center gap-2">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-[#0F6CBD] text-white">
              <Layers className="h-4 w-4" />
            </div>
            {!collapsed && (
              <div className="min-w-0 leading-tight">
                <div className="truncate text-[13px] font-semibold">News-to-Biz</div>
                <div className="truncate text-[10px] text-slate-500">ศูนย์จัดการข้อมูลข่าวสู่ธุรกิจ</div>
              </div>
            )}
          </div>
          <button
            type="button"
            className="rounded-md p-1 text-slate-500 hover:bg-slate-100"
            onClick={() => setCollapsed((v) => !v)}
            aria-label="ย่อเมนู"
          >
            {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
        </div>
        <nav className="min-h-0 flex-1 space-y-3 overflow-y-auto px-2 py-3">
          {GROUPS.map((g) => (
            <div key={g.id} data-testid={`rail-group-${g.id}`}>
              {!collapsed ? (
                <div className="mb-1 flex items-baseline justify-between gap-2 px-3">
                  <span className="text-[11px] font-semibold text-slate-500">{g.title}</span>
                  {g.tag && <span className="text-[9px] font-semibold uppercase tracking-wider text-slate-400">{g.tag}</span>}
                </div>
              ) : (
                <div className="mx-3 mb-1 border-t border-line" />
              )}
              <div className="space-y-0.5">
                {g.items.map((it) => {
                  const active = isActive(it);
                  return (
                    <button
                      key={it.testKey}
                      type="button"
                      data-testid={`nav-${it.testKey}`}
                      title={collapsed ? `${g.title}${g.tag ? ` (${g.tag})` : ""} · ${it.label}` : undefined}
                      aria-current={active ? "page" : undefined}
                      onClick={() => (it.explore ? openExplore(it.explore) : onNav(it.nav))}
                      className={`relative flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-[13px] font-medium transition-colors ${
                        active ? "bg-[#EBF3FC] text-[#0F6CBD]" : "text-slate-700 hover:bg-[#F0F2F5]"
                      } ${collapsed ? "justify-center px-0" : ""}`}
                    >
                      {active && <span className="absolute inset-y-1.5 left-0 w-[3px] rounded-r bg-[#0F6CBD]" />}
                      <span className="shrink-0">{it.icon}</span>
                      {!collapsed && <span className="truncate">{it.label}</span>}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>
        {!collapsed && (
          <div className="shrink-0 border-t border-line px-4 py-2.5 text-[11px] leading-snug text-slate-500">
            ข้อมูลไหลเข้า → ระบบประมวลผลเอง → ได้โอกาสทางธุรกิจ
            <br />
            <span className="text-slate-400">กดดูต้นฉบับย้อนกลับได้ทุกจุด</span>
          </div>
        )}
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center justify-between gap-3 border-b border-line bg-white px-4" data-testid="studio-header">
          <nav className="flex min-w-0 items-center gap-1 text-[12px] text-slate-500" aria-label="Breadcrumb" data-testid="studio-breadcrumb">
            <span className="shrink-0">News-to-Biz</span>
            {group && group.id !== "overview" && (
              <>
                <ChevronRight className="h-3 w-3 shrink-0 text-slate-300" />
                <span className="hidden shrink-0 md:inline">{group.title.replace(/^\d\s·\s/, "")}</span>
              </>
            )}
            {item && (
              <>
                <ChevronRight className="h-3 w-3 shrink-0 text-slate-300" />
                <span className="truncate font-semibold text-slate-900">{item.label}</span>
              </>
            )}
            {!item && nav === "explore" && crumb && (
              <>
                <ChevronRight className="h-3 w-3 shrink-0 text-slate-300" />
                <span className="truncate font-semibold text-slate-900">{crumb}</span>
              </>
            )}
          </nav>
          <div className="flex shrink-0 items-center gap-3">
            <span
              className="hidden items-center gap-1.5 rounded-full border border-line bg-[#FAFBFD] px-2.5 py-1 text-[11px] font-medium text-slate-700 lg:inline-flex"
              data-testid="studio-live-status"
              data-state={live}
              title={liveMeta[live].hint}
            >
              <span className={`h-2 w-2 rounded-full ${liveMeta[live].dot} ${live === "healthy" ? "animate-pulse" : ""}`} />
              {liveMeta[live].text}
            </span>
            <div className="flex items-center overflow-hidden rounded-md border border-slate-300" role="group" aria-label="มุมมองตามสิทธิ์">
              {(["admin", "user", "viewer"] as RoleType[]).map((role) => (
                <button
                  key={role}
                  type="button"
                  data-testid={`switch-role-${role}`}
                  title={`สลับเป็นมุมมอง ${ROLE_VIEW_TH[role]} (${role})`}
                  onClick={() => onRole(role)}
                  className={`px-2 py-1 text-[11px] font-semibold uppercase ${
                    user.role === role ? "bg-[#0F6CBD] text-white" : "bg-white text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  {role}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2 border-l border-line pl-3">
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[#0F6CBD] text-[11px] font-bold text-white">
                {(user.display_name || user.email).slice(0, 1).toUpperCase()}
              </span>
              <div className="hidden leading-tight sm:block">
                <div className="text-[12px] font-semibold" data-testid="current-user-name">
                  {user.display_name}
                </div>
                <div className="text-[10px] text-slate-500">{user.email}</div>
              </div>
              <span
                data-testid="current-user-role"
                className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${ROLE_BADGE[user.role]}`}
              >
                {user.role}
              </span>
            </div>
            <button
              type="button"
              data-testid="logout-btn"
              onClick={onLogout}
              className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2 py-1 text-[12px] text-slate-700 hover:bg-slate-50"
            >
              <LogOut className="h-3.5 w-3.5" /> ออก
            </button>
          </div>
        </header>
        <main className="flex-1 p-5">{children}</main>
      </div>
    </div>
  );
}
