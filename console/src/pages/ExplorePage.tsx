import React, { useState } from "react";
import { AuthUser } from "../api";
import { AnalysisPage } from "./AnalysisPage";
import { InternalDbPage } from "./InternalDbPage";

type Tab = "graph" | "knowledge" | "signals";

export const ExplorePage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [tab, setTab] = useState<Tab>("graph");
  const tabs: Array<{ id: Tab; label: string }> = [
    { id: "graph", label: "กราฟและผลวิเคราะห์" },
    { id: "knowledge", label: "ฐานข้อมูลภายใน" },
    { id: "signals", label: "โอกาส" },
  ];
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-2xl font-bold">สำรวจข้อมูล</h2>
        <p className="text-sm text-slate-500">กราฟ Neo4j, ฐานภายใน และโอกาสที่จับคู่แล้ว</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {tabs.map((item) => (
          <button
            key={item.id}
            type="button"
            data-testid={`explore-tab-${item.id}`}
            onClick={() => setTab(item.id)}
            className={`rounded-lg px-3 py-1.5 text-sm ${tab === item.id ? "bg-slate-900 text-white" : "border border-slate-200 bg-white"}`}
          >
            {item.label}
          </button>
        ))}
      </div>
      {tab === "knowledge" && <InternalDbPage actor={actor} />}
      {tab !== "knowledge" && <AnalysisPage actor={actor} />}
    </div>
  );
};
