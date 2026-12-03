import React, { useEffect, useState } from "react";
import { Database, GitMerge, Server, Target, TrendingUp } from "lucide-react";
import { AuthUser } from "../api";
import { InternalDbPage } from "./InternalDbPage";
import { DataAssetsPanel } from "../components/explore/DataAssetsPanel";
import { KnowledgeFusionPanel } from "../components/explore/KnowledgeFusionPanel";
import { TrendsPanel } from "../components/explore/TrendsPanel";
import { OpportunitiesPanel } from "../components/explore/OpportunitiesPanel";
import { PageHeader, cx } from "../components/FoundryUI";
import { useStudio } from "../components/StudioContext";
import { EXPLORE_TAB_TH } from "../constants";

type Tab = "assets" | "graph" | "trends" | "signals" | "knowledge";

const TABS: Array<{ id: Tab; label: string; icon: React.ReactNode }> = [
  { id: "assets", label: EXPLORE_TAB_TH.assets, icon: <Database className="h-4 w-4" /> },
  { id: "graph", label: EXPLORE_TAB_TH.graph, icon: <GitMerge className="h-4 w-4" /> },
  { id: "trends", label: EXPLORE_TAB_TH.trends, icon: <TrendingUp className="h-4 w-4" /> },
  { id: "signals", label: EXPLORE_TAB_TH.signals, icon: <Target className="h-4 w-4" /> },
  { id: "knowledge", label: EXPLORE_TAB_TH.knowledge, icon: <Server className="h-4 w-4" /> },
];

export const ExplorePage: React.FC<{ actor: AuthUser; initialTab?: Tab }> = ({ actor, initialTab = "assets" }) => {
  const [tab, setTab] = useState<Tab>(initialTab);
  const { setCrumb } = useStudio();

  useEffect(() => {
    setTab(initialTab);
  }, [initialTab]);

  useEffect(() => {
    setCrumb(TABS.find((t) => t.id === tab)?.label ?? null);
    return () => setCrumb(null);
  }, [tab, setCrumb]);

  return (
    <div className="space-y-4">
      <PageHeader
        icon={<Database className="h-5 w-5" />}
        title="ค้นหา วิเคราะห์ และนำเสนอผล"
        subtitle="เริ่มจากข้อมูลดิบต้นฉบับ แล้วไล่ดูว่าระบบวิเคราะห์เป็นแนวโน้ม ความเชื่อมโยง และโอกาสทางธุรกิจอย่างไร — ทุกจุดกดย้อนกลับไปดูต้นฉบับได้"
      />
      <div className="flex flex-wrap gap-1 border-b border-line" role="tablist">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            data-testid={`explore-tab-${item.id}`}
            onClick={() => setTab(item.id)}
            className={cx("f-tab", tab === item.id && "f-tab-active")}
          >
            {item.icon}
            {item.label}
          </button>
        ))}
      </div>
      {tab === "assets" && <DataAssetsPanel actor={actor} />}
      {tab === "graph" && <KnowledgeFusionPanel actor={actor} />}
      {tab === "trends" && <TrendsPanel actor={actor} />}
      {tab === "signals" && <OpportunitiesPanel actor={actor} />}
      {tab === "knowledge" && <InternalDbPage actor={actor} />}
    </div>
  );
};
