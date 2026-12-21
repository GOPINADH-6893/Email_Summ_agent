import { useEffect, useState } from "react";
import { FileText, Sparkles, MessageSquare, ShieldCheck, Wrench } from "lucide-react";
import { api, DocumentDetail, MeetingBriefDetail } from "../api/client";
import { DocumentPreviewDrawer } from "../components/DocumentPreviewDrawer";

const SECTION_ORDER = [
  "Executive Summary",
  "Regional Business Overview",
  "Value Performance",
  "Volume Performance",
  "Inventory Position",
  "Historical Trends",
  "Important Business Developments",
  "HCP Insights",
  "Regional Team Feedback",
  "Important Email Discussions",
  "Risks and Opportunities",
  "Key Talking Points",
  "Suggested Questions for the Meeting",
];

const FOCUS_TOPICS = [
  "HCP Insights",
  "Sales Performance",
  "Value",
  "Volume",
  "Inventory",
  "Market Updates",
  "Regional Feedback",
  "Business Risks",
  "Opportunities",
];

interface Props {
  initialBriefId: string | null;
  onContinueInChat: (brief: MeetingBriefDetail) => void;
}

export function MeetingPrepPage({ initialBriefId, onContinueInChat }: Props) {
  const [region, setRegion] = useState("China");
  const [period, setPeriod] = useState("latest");
  const [context, setContext] = useState("Monthly commercial, inventory & HCP performance review");
  const [selectedCategories, setSelectedCategories] = useState<string[]>([]);
  const [prompt, setPrompt] = useState("");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [brief, setBrief] = useState<MeetingBriefDetail | null>(null);
  const [previewDoc, setPreviewDoc] = useState<DocumentDetail | null>(null);

  useEffect(() => {
    if (!initialBriefId) return;
    api.getBrief(initialBriefId).then(setBrief).catch(() => {});
  }, [initialBriefId]);

  const toggleCategory = (cat: string) => {
    setSelectedCategories((prev) => (prev.includes(cat) ? prev.filter((c) => c !== cat) : [...prev, cat]));
  };

  const handleGenerate = async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await api.generateBrief({
        region,
        reporting_period: period,
        meeting_context: context,
        prompt,
        focus_categories: selectedCategories,
      });
      setBrief(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to generate brief");
    } finally {
      setLoading(false);
    }
  };

  const openCitation = async (docId: string) => {
    try {
      const detail = await api.getDocument(docId);
      setPreviewDoc(detail);
    } catch {
      // ignore
    }
  };

  const badgeStyle = (etype: string) => {
    if (etype === "VERIFIED_FACT") return "bg-emerald-50 text-emerald-700 border-emerald-200";
    if (etype === "SOURCE_REPORTED_EXPLANATION") return "bg-blue-50 text-blue-700 border-blue-200";
    return "bg-amber-50 text-amber-800 border-amber-200";
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Meeting Preparation</h1>
        <p className="text-sm text-slate-500">
          Generate a 13-section, evidence-backed regional brief combining Pandas math, emails, and attachments.
        </p>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">Target Region</label>
            <select
              value={region}
              onChange={(e) => setRegion(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs"
            >
              <option value="China">China</option>
              <option value="APAC">APAC</option>
              <option value="Japan">Japan</option>
              <option value="India">India</option>
              <option value="EMEA">EMEA</option>
              <option value="North America">North America</option>
              <option value="LATAM">LATAM</option>
              <option value="All">All Regions</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">Reporting Period</label>
            <input
              type="text"
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
              placeholder="latest or 2026-10"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">Meeting Context</label>
            <input
              type="text"
              value={context}
              onChange={(e) => setContext(e.target.value)}
              placeholder="e.g. Quarterly business review"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs"
            />
          </div>
        </div>
        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <label className="block text-xs font-semibold text-slate-700">
              Focus Topic Filter (Leave unselected for full 13-section brief)
            </label>
            {selectedCategories.length > 0 && (
              <button
                type="button"
                onClick={() => setSelectedCategories([])}
                className="text-[11px] font-medium text-indigo-600 hover:underline"
              >
                Clear ({selectedCategories.length})
              </button>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {FOCUS_TOPICS.map((cat) => {
              const active = selectedCategories.includes(cat);
              return (
                <button
                  key={cat}
                  type="button"
                  onClick={() => toggleCategory(cat)}
                  className={`rounded-full border px-3 py-1 text-[11px] font-medium transition-colors ${
                    active
                      ? "border-indigo-600 bg-indigo-600 text-white"
                      : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  {cat}
                </button>
              );
            })}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="text"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder='Optional custom instruction (e.g. "Prepare me for my upcoming meeting with China covering latest monthly performance")'
            className="flex-1 min-w-[260px] rounded-lg border border-slate-200 px-3 py-2 text-xs"
          />
          <button
            onClick={handleGenerate}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2 text-xs font-semibold text-white shadow-xs hover:bg-indigo-700 disabled:opacity-50"
          >
            <Sparkles className="h-4 w-4" />
            {loading ? "Analyzing Emails & Reports..." : "Generate Meeting Brief"}
          </button>
        </div>
        {err && <p className="text-xs text-red-600">{err}</p>}
      </div>

      {brief && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50/70 px-5 py-4">
            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-indigo-700">
                Brief Ready · {brief.region} · {brief.reporting_period}
              </div>
              <div className="text-sm font-medium text-slate-900">
                {brief.citations?.length ?? 0} verified source references consulted
              </div>
            </div>
            <button
              onClick={() => onContinueInChat(brief)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-2 text-xs font-semibold text-indigo-700 shadow-xs border border-indigo-200 hover:bg-indigo-50"
            >
              <MessageSquare className="h-3.5 w-3.5" />
              Ask Follow-up Questions
            </button>
          </div>

          {brief.correlated_insights && brief.correlated_insights.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="mb-3 flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                <h2 className="text-sm font-semibold text-slate-900">Cross-Document Intelligence</h2>
              </div>
              <div className="space-y-2.5">
                {brief.correlated_insights.map((ins, i) => (
                  <div key={i} className="rounded-lg border border-slate-100 bg-slate-50 p-3 text-xs">
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <span className={`rounded border px-2 py-0.5 text-[10px] font-semibold ${badgeStyle(ins.epistemic_type)}`}>
                        {ins.epistemic_type}
                      </span>
                      <span className="text-[11px] text-slate-500">
                        {(ins.supporting_sources || []).join(", ")}
                      </span>
                    </div>
                    <p className="text-slate-800">{ins.observation}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {SECTION_ORDER.map((secName) => {
              const sec = brief.sections?.[secName];
              if (!sec) return null;
              return (
                <div key={secName} className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
                  <div className="mb-2 flex items-center gap-2">
                    <FileText className="h-4 w-4 text-indigo-600" />
                    <h3 className="text-sm font-semibold text-slate-900">{secName}</h3>
                  </div>
                  <p className="text-xs leading-relaxed text-slate-700">{sec.summary}</p>
                  {sec.key_points && sec.key_points.length > 0 && (
                    <ul className="mt-2.5 list-disc space-y-1 pl-4 text-xs text-slate-700">
                      {sec.key_points.map((pt, idx) => (
                        <li key={idx}>{pt}</li>
                      ))}
                    </ul>
                  )}
                  {sec.sources && sec.sources.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-1">
                      {sec.sources.map((s) => (
                        <span key={s} className="rounded bg-slate-100 px-2 py-0.5 text-[10px] text-slate-600">
                          {s}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {brief.citations && brief.citations.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
              <h3 className="mb-3 text-sm font-semibold text-slate-900">
                Supporting Source References (Click to Inspect Original)
              </h3>
              <div className="flex flex-wrap gap-2">
                {brief.citations.map((c, idx) => (
                  <button
                    key={`${c.document_id}-${idx}`}
                    onClick={() => openCitation(c.document_id)}
                    className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-left text-xs hover:border-indigo-300 hover:bg-indigo-50"
                  >
                    <div className="font-semibold text-slate-800">{c.filename}</div>
                    <div className="text-[11px] text-slate-500">
                      {c.location_label} · {c.region} · {c.reporting_period}
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {brief.tool_trace && brief.tool_trace.length > 0 && (
            <details className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
              <summary className="flex cursor-pointer items-center gap-2 font-semibold text-slate-700">
                <Wrench className="h-3.5 w-3.5 text-slate-500" />
                LangGraph Agent Tool Trace ({brief.tool_trace.length} steps)
              </summary>
              <div className="mt-3 space-y-2">
                {brief.tool_trace.map((t, i) => (
                  <div key={i} className="rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-700">
                    <strong>{t.tool}</strong>({JSON.stringify(t.args)}) → {t.result_summary}
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      )}

      <DocumentPreviewDrawer
        doc={previewDoc}
        onClose={() => setPreviewDoc(null)}
        onSelectDocId={openCitation}
      />
    </div>
  );
}
