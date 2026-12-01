import React, { useEffect, useState } from "react";
import { AuthUser, apiFetch } from "../api";

interface LinkItem {
  name: string;
  url: string;
}

interface Pipeline {
  id: string;
  label: string;
  summary: string;
  hub_name: string;
  hub_url: string;
  extra_hubs: LinkItem[];
  active: LinkItem[];
}

export const SourcesPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [pipes, setPipes] = useState<Pipeline[]>([]);
  const [activeId, setActiveId] = useState("gov");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = async () => {
      try {
        const res = await apiFetch<{ pipelines: Pipeline[] }>("/v1/source-catalog", actor);
        setPipes(res.pipelines);
        if (res.pipelines[0]) setActiveId(res.pipelines[0].id);
      } catch (e: unknown) {
        setError(e instanceof Error ? e.message : "โหลดแหล่งข่าวไม่สำเร็จ");
      }
    };
    void load();
  }, [actor]);

  const current = pipes.find((p) => p.id === activeId) ?? pipes[0];

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-900">แหล่งข่าว</h2>
        <p className="text-sm text-slate-500">สี่สายที่เปิดติดตามอยู่แล้ว ไม่ใช่เว็บข่าวทั่วไปแบบไม่เจาะจง</p>
      </div>
      {error && <div className="rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>}

      <div className="flex flex-wrap gap-2">
        {pipes.map((p) => (
          <button
            key={p.id}
            type="button"
            data-testid={`source-tab-${p.id}`}
            onClick={() => setActiveId(p.id)}
            className={`rounded-full px-4 py-2 text-sm font-medium ${
              current?.id === p.id ? "bg-slate-900 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200"
            }`}
          >
            {p.label}
          </button>
        ))}
      </div>

      {current && (
        <section className="space-y-4" data-testid="active-sources">
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-sm text-slate-500">หน้าสรุปของสายนี้</div>
            <a className="text-lg font-semibold text-blue-700 underline" href={current.hub_url} target="_blank" rel="noreferrer">
              {current.hub_name}
            </a>
            <p className="mt-2 text-sm text-slate-600">{current.summary}</p>
            {current.extra_hubs.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-3 text-sm">
                {current.extra_hubs.map((h) => (
                  <a key={h.url} className="text-blue-700 underline" href={h.url} target="_blank" rel="noreferrer">
                    {h.name}
                  </a>
                ))}
              </div>
            )}
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {current.active.map((item) => (
              <a
                key={item.url}
                href={item.url}
                target="_blank"
                rel="noreferrer"
                className="rounded-xl border border-slate-200 bg-white p-4 hover:border-slate-400"
              >
                <div className="font-medium text-slate-900">{item.name}</div>
                <div className="mt-1 truncate text-sm text-slate-500">{item.url}</div>
                <div className="mt-2 text-xs font-medium text-emerald-700">เปิดติดตามแล้ว</div>
              </a>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};
