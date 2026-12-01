import React, { useEffect, useState } from "react";
import { BookOpen, Check, GitFork, Plus, RefreshCw, Sliders, Sparkles, X } from "lucide-react";
import { AuthUser, apiFetch } from "../api";

interface KeywordRow {
  keyword_id: string;
  term: string;
  bucket: string;
  weight: number;
  synonyms: Array<{ synonym_id: string; term: string; lang: string }>;
}

interface ProposalRow {
  proposal_id: string;
  terms: string[];
  reason: string;
  proposed_by: string;
  status: string;
}

interface TaggedRow {
  raw_id: string;
  title: string | null;
  type: string;
  bucket: string;
  keywords: Array<{ term: string; score: number }>;
  synonyms: string[];
  topic_tags: string[];
  relevance_score: number;
  pass: boolean;
  qa_reason: string | null;
}

interface OntologyData {
  active: {
    version_id: string;
    name: string;
    base_classes: Array<{ name: string; desc: string }>;
    domain_classes: Array<{ layer: string; classes: string[] }>;
    relations: string[];
  } | null;
}

function o3TargetsForType(docType: string): string[] {
  const routes = ["Step 4 (Graph)"];
  if (docType === "law") routes.push("Step 5 (Law Diff)");
  if (["line", "news", "agency", "report"].includes(docType)) routes.push("Step 6 (Signal)");
  if (["news", "agency", "report"].includes(docType)) routes.push("Step 7 (SI Ontology)");
  return routes;
}

export const RegistryPage: React.FC<{ actor: AuthUser }> = ({ actor }) => {
  const [keywords, setKeywords] = useState<KeywordRow[]>([]);
  const [proposals, setProposals] = useState<ProposalRow[]>([]);
  const [tagged, setTagged] = useState<TaggedRow[]>([]);
  const [ontology, setOntology] = useState<OntologyData["active"]>(null);
  const [relThresh, setRelThresh] = useState(0.35);
  const [simThresh, setSimThresh] = useState(65);
  const [term, setTerm] = useState("");
  const [bucket, setBucket] = useState("policy");
  const [synonymsText, setSynonymsText] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      const [kw, pr, ont, tg, st] = await Promise.all([
        apiFetch<KeywordRow[]>("/v1/keywords", actor),
        apiFetch<ProposalRow[]>("/v1/keywords/proposals", actor),
        apiFetch<OntologyData>("/v1/ontology", actor),
        apiFetch<TaggedRow[]>("/v1/pipeline/tagged", actor),
        apiFetch<{ value: { relevance_threshold: number; similarity_threshold_pct: number } }>(
          "/v1/pipeline/settings",
          actor
        ),
      ]);
      setKeywords(kw);
      setProposals(pr);
      setOntology(ont.active);
      setTagged(tg);
      if (st?.value) {
        setRelThresh(st.value.relevance_threshold);
        setSimThresh(st.value.similarity_threshold_pct);
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load registry");
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleSaveSettings = async (reprocess: boolean) => {
    setError(null);
    setNotice(null);
    try {
      await apiFetch("/v1/pipeline/settings", actor, {
        method: "PUT",
        body: JSON.stringify({
          relevance_threshold: relThresh,
          similarity_threshold_pct: simThresh,
          auto_qa_sample_rate: 0.25,
        }),
      });
      if (reprocess) {
        const res = await apiFetch<{ requeued: number }>("/v1/pipeline/reprocess", actor, {
          method: "POST",
        });
        setNotice(`บันทึกเกณฑ์คะแนนแล้ว และส่ง ${res.requeued} รายการเข้า Step 3–7 ใหม่`);
        setTimeout(() => {
          void load();
        }, 1800);
      } else {
        setNotice("บันทึกเกณฑ์คะแนน Step 3 & Step 6 เรียบร้อย");
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to save settings");
    }
  };

  const handleAddKeyword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!term.trim()) return;
    setError(null);
    try {
      await apiFetch("/v1/keywords", actor, {
        method: "POST",
        body: JSON.stringify({
          term,
          bucket,
          weight: 1.2,
          synonyms: synonymsText
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
        }),
      });
      setTerm("");
      setSynonymsText("");
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Add keyword failed");
    }
  };

  const handleDecision = async (proposalId: string, decision: "approve" | "reject") => {
    setError(null);
    try {
      await apiFetch(`/v1/keywords/proposals/${proposalId}/decision`, actor, {
        method: "POST",
        body: JSON.stringify({ decision, bucket: "policy" }),
      });
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Decision failed");
    }
  };

  const canEdit = actor.role === "admin" || actor.role === "user";

  return (
    <div className="space-y-8">
      <div>
        <h2 className="text-2xl font-bold text-slate-900">
          Step 3: คำสำคัญ · เกณฑ์คะแนน · O3 Router & Ontology ({ontology?.version_id || "v2.1-si-1.0"})
        </h2>
        <p className="text-sm text-slate-500">
          USER ตั้งคำสำคัญ คำพ้อง เกณฑ์คะแนน Step 3 / Step 6 และตรวจสอบการแยกเส้นทางอัตโนมัติ (O3)
        </p>
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div>
      )}
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>
      )}

      {/* Threshold Settings */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="mb-3 flex items-center gap-2 text-base font-semibold text-slate-900">
          <Sliders className="h-4 w-4 text-blue-600" />
          ตั้งเกณฑ์คะแนน Step 3 และ Step 6 (User Owned)
        </h3>
        <div className="grid items-end gap-4 md:grid-cols-4">
          <div>
            <label htmlFor="rel-threshold" className="mb-1 block text-xs font-medium text-slate-600">
              Step 3 Relevance Threshold (0.10 – 0.90)
            </label>
            <input
              id="rel-threshold"
              type="number"
              step="0.05"
              min="0.1"
              max="0.95"
              value={relThresh}
              disabled={!canEdit}
              onChange={(e) => setRelThresh(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="sim-threshold" className="mb-1 block text-xs font-medium text-slate-600">
              Step 6 Known Similarity % Threshold
            </label>
            <input
              id="sim-threshold"
              type="number"
              step="5"
              min="10"
              max="95"
              value={simThresh}
              disabled={!canEdit}
              onChange={(e) => setSimThresh(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <button
            type="button"
            disabled={!canEdit}
            data-testid="save-thresholds-btn"
            onClick={() => void handleSaveSettings(false)}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50 disabled:opacity-40"
          >
            บันทึกเกณฑ์
          </button>
          <button
            type="button"
            disabled={!canEdit}
            data-testid="save-and-reprocess-btn"
            onClick={() => void handleSaveSettings(true)}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-40"
          >
            <RefreshCw className="h-4 w-4" /> บันทึกและรัน Step 3–7 ใหม่
          </button>
        </div>
      </div>

      {/* O3 Routing & Tagged Records */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="mb-3 flex items-center gap-2 text-base font-semibold text-slate-900">
          <GitFork className="h-4 w-4 text-teal-600" />
          ผลกำกับคำสำคัญและเส้นทาง O3 (tagged_records · {tagged.length} รายการ)
        </h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-2 pr-3">Raw ID / Title</th>
                <th className="py-2 pr-3">Type · Bucket</th>
                <th className="py-2 pr-3">Keywords Matched</th>
                <th className="py-2 pr-3">Score / QA</th>
                <th className="py-2">O3 Auto-Routing</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {tagged.map((t) => (
                <tr key={t.raw_id}>
                  <td className="py-2.5 pr-3">
                    <div className="font-mono text-[11px] font-bold text-slate-700">{t.raw_id}</div>
                    <div className="font-medium text-slate-900">{t.title || t.raw_id}</div>
                  </td>
                  <td className="py-2.5 pr-3">
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-700">{t.type}</span>{" "}
                    <span className="rounded bg-blue-50 px-2 py-0.5 text-blue-700">{t.bucket}</span>
                  </td>
                  <td className="py-2.5 pr-3">
                    <div className="flex flex-wrap gap-1">
                      {t.keywords.map((k) => (
                        <span key={k.term} className="rounded bg-amber-50 px-2 py-0.5 text-amber-900">
                          {k.term} ({k.score})
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="py-2.5 pr-3">
                    <span
                      className={`rounded-full px-2.5 py-0.5 font-semibold ${
                        t.pass ? "bg-emerald-100 text-emerald-700" : "bg-rose-100 text-rose-700"
                      }`}
                    >
                      {t.relevance_score} · {t.pass ? "PASS" : "FILTERED"}
                    </span>
                  </td>
                  <td className="py-2.5">
                    {t.pass ? (
                      <div className="flex flex-wrap gap-1">
                        {o3TargetsForType(t.type).map((dst) => (
                          <span key={dst} className="rounded bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700">
                            {dst}
                          </span>
                        ))}
                      </div>
                    ) : (
                      <span className="text-slate-400">หยุดที่ Raw Zone</span>
                    )}
                  </td>
                </tr>
              ))}
              {tagged.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-6 text-center text-slate-400">
                    ยังไม่มีรายการใน Step 3 — กด "รันสาธิตครบวงจร" บนหน้าแรกหรืออัปโหลดเอกสาร
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Keyword Approval Queue */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="mb-3 flex items-center gap-2 text-base font-semibold text-slate-900">
          <Sparkles className="h-4 w-4 text-amber-500" />
          คิวคำสำคัญรออนุมัติ (เสนอจาก Agent / MCP propose_keywords)
        </h3>
        <div className="space-y-2.5" data-testid="keyword-proposals-list">
          {proposals.map((p) => (
            <div
              key={p.proposal_id}
              data-testid={`proposal-${p.proposal_id}`}
              className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm"
            >
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs text-slate-500">{p.proposal_id}</span>
                  {p.terms.map((t) => (
                    <span key={t} className="rounded-md bg-amber-100 px-2 py-0.5 font-semibold text-amber-900">
                      {t}
                    </span>
                  ))}
                  <span className="text-xs text-slate-500">โดย {p.proposed_by}</span>
                </div>
                <p className="mt-1 text-xs text-slate-600">{p.reason}</p>
              </div>
              <div className="flex items-center gap-2">
                {p.status === "pending" ? (
                  <>
                    <button
                      type="button"
                      disabled={!canEdit}
                      onClick={() => void handleDecision(p.proposal_id, "approve")}
                      data-testid={`approve-proposal-${p.proposal_id}`}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-40"
                    >
                      <Check className="h-3.5 w-3.5" /> อนุมัติ
                    </button>
                    <button
                      type="button"
                      disabled={!canEdit}
                      onClick={() => void handleDecision(p.proposal_id, "reject")}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-40"
                    >
                      <X className="h-3.5 w-3.5" /> ปฏิเสธ
                    </button>
                  </>
                ) : (
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      p.status === "approved" ? "bg-emerald-100 text-emerald-700" : "bg-slate-200 text-slate-700"
                    }`}
                  >
                    {p.status}
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Approved Keywords */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="mb-4 text-base font-semibold text-slate-900">ทะเบียนคำสำคัญและคำพ้อง (KW-01)</h3>
        <form onSubmit={(e) => void handleAddKeyword(e)} className="mb-4 grid gap-3 rounded-lg bg-slate-50 p-3.5 md:grid-cols-4">
          <input
            type="text"
            placeholder="คำสำคัญใหม่"
            value={term}
            onChange={(e) => setTerm(e.target.value)}
            disabled={!canEdit}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          />
          <input
            type="text"
            placeholder="คำพ้องคั่นด้วย ,"
            value={synonymsText}
            onChange={(e) => setSynonymsText(e.target.value)}
            disabled={!canEdit}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          />
          <select
            aria-label="Keyword Bucket"
            value={bucket}
            onChange={(e) => setBucket(e.target.value)}
            disabled={!canEdit}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            {["news", "policy", "laws", "agency", "technology", "capability"].map((b) => (
              <option key={b} value={b}>
                bucket: {b}
              </option>
            ))}
          </select>
          <button
            type="submit"
            disabled={!canEdit}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-40"
          >
            <Plus className="h-4 w-4" /> เพิ่มคำสำคัญ
          </button>
        </form>

        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {keywords.map((k) => (
            <div key={k.keyword_id} className="rounded-lg border border-slate-200 p-3">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-slate-900">{k.term}</span>
                <span className="rounded bg-blue-50 px-2 py-0.5 text-xs text-blue-700">{k.bucket}</span>
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {k.synonyms.map((s) => (
                  <span key={s.synonym_id} className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                    {s.term}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Unified Ontology */}
      {ontology && (
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h3 className="mb-4 flex items-center gap-2 text-base font-semibold text-slate-900">
            <BookOpen className="h-4 w-4 text-indigo-600" />
            {ontology.name}
          </h3>
          <div className="grid gap-4 lg:grid-cols-4">
            <div className="rounded-lg border border-indigo-100 bg-indigo-50/50 p-3.5">
              <div className="mb-2 text-xs font-bold uppercase text-indigo-800">Base Layer (v2.1)</div>
              <ul className="space-y-1.5 text-xs">
                {ontology.base_classes.map((bc) => (
                  <li key={bc.name}>
                    <strong className="text-slate-900">{bc.name}:</strong>{" "}
                    <span className="text-slate-600">{bc.desc}</span>
                  </li>
                ))}
              </ul>
            </div>
            {ontology.domain_classes.map((dc) => (
              <div key={dc.layer} className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
                <div className="mb-2 text-xs font-bold text-slate-800">{dc.layer}</div>
                <div className="flex flex-wrap gap-1.5">
                  {dc.classes.map((cls) => (
                    <span
                      key={cls}
                      className="rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-800"
                    >
                      {cls}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
