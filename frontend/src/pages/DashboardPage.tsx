import { FileText, Mail, Table, Globe, Sparkles, Database, ArrowRight, Trash2 } from "lucide-react";
import { DashboardStats } from "../api/client";

interface Props {
  stats: DashboardStats | null;
  loading: boolean;
  onLoadSample: () => void;
  onClearSample: () => void;
  onNavigate: (tab: "documents" | "prep" | "chat") => void;
  onOpenBrief: (briefId: string) => void;
}

export function DashboardPage({ stats, loading, onLoadSample, onClearSample, onNavigate, onOpenBrief }: Props) {
  const kpis = [
    { label: "Total Documents", value: stats?.total_documents ?? 0, icon: FileText, color: "text-indigo-600 bg-indigo-50" },
    { label: "Emails Analyzed", value: stats?.total_emails ?? 0, icon: Mail, color: "text-blue-600 bg-blue-50" },
    { label: "Structured Tables", value: stats?.total_tables ?? 0, icon: Table, color: "text-emerald-600 bg-emerald-50" },
    { label: "Connected Mailboxes", value: stats?.connected_accounts ?? 0, icon: Database, color: "text-amber-600 bg-amber-50" },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Executive Intelligence Dashboard</h1>
          <p className="text-sm text-slate-500">
            Connect Gmail or upload business reports to generate evidence-backed regional meeting briefs.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <span
            className={`rounded-full px-3 py-1 text-xs font-medium ${
              stats?.llm_configured
                ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                : "bg-amber-50 text-amber-800 border border-amber-200"
            }`}
          >
            {stats?.llm_configured ? "LLM Connected" : "LLM Key Not Set (Deterministic Mode)"}
          </span>
          <button
            onClick={onLoadSample}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-xs hover:bg-slate-50 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5 text-amber-500" />
            Load Synthetic China Sample Pack
          </button>
          <button
            onClick={onClearSample}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-600 shadow-xs hover:bg-red-50 hover:text-red-700 disabled:opacity-50"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear Sample Data
          </button>
          <button
            onClick={() => onNavigate("prep")}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-indigo-700"
          >
            Prepare Meeting Brief
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {kpis.map((k) => {
          const Icon = k.icon;
          return (
            <div key={k.label} className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-500">{k.label}</span>
                <span className={`rounded-lg p-2 ${k.color}`}>
                  <Icon className="h-4 w-4" />
                </span>
              </div>
              <div className="mt-3 text-2xl font-bold text-slate-900">{k.value}</div>
            </div>
          );
        })}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="mb-4 flex items-center gap-2">
            <Globe className="h-4 w-4 text-indigo-600" />
            <h2 className="text-sm font-semibold text-slate-900">Documents by Region</h2>
          </div>
          {stats && Object.keys(stats.documents_by_region).length > 0 ? (
            <div className="space-y-2.5">
              {Object.entries(stats.documents_by_region).map(([region, count]) => (
                <div key={region} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-xs">
                  <span className="font-medium text-slate-800">{region}</span>
                  <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 font-semibold text-indigo-700">
                    {count}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              No documents ingested yet. Connect Gmail or load the China sample pack to get started.
            </p>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">Recent Uploads & Emails</h2>
            <button
              onClick={() => onNavigate("documents")}
              className="text-xs font-medium text-indigo-600 hover:underline"
            >
              View all
            </button>
          </div>
          {stats && stats.recent_uploads.length > 0 ? (
            <div className="space-y-2">
              {stats.recent_uploads.map((d) => (
                <div key={d.id} className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2 text-xs">
                  <div className="min-w-0 pr-2">
                    <div className="truncate font-medium text-slate-800">{d.filename}</div>
                    <div className="text-[11px] text-slate-500">
                      {d.region} · {d.reporting_period} · {d.source_type}
                    </div>
                  </div>
                  {d.is_sample && (
                    <span className="shrink-0 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                      SAMPLE
                    </span>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-500">No uploads yet.</p>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">Recent Meeting Briefs</h2>
            <button
              onClick={() => onNavigate("prep")}
              className="text-xs font-medium text-indigo-600 hover:underline"
            >
              New brief
            </button>
          </div>
          {stats && stats.recent_briefs.length > 0 ? (
            <div className="space-y-2">
              {stats.recent_briefs.map((b) => (
                <button
                  key={b.id}
                  onClick={() => onOpenBrief(b.id)}
                  className="w-full rounded-lg border border-slate-100 px-3 py-2 text-left text-xs hover:border-indigo-200 hover:bg-indigo-50/40"
                >
                  <div className="font-semibold text-slate-900">
                    {b.region} — {b.reporting_period}
                  </div>
                  <div className="truncate text-[11px] text-slate-500">
                    {b.meeting_context || "Regional meeting preparation brief"}
                  </div>
                </button>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-500">No meeting briefs generated yet.</p>
          )}
        </div>
      </div>
    </div>
  );
}
