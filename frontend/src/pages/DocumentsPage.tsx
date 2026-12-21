import { useEffect, useState } from "react";
import { Mail, RefreshCw, Upload, Search, Eye, Trash2, CheckCircle2, AlertCircle, ChevronDown, ChevronRight, GitBranch } from "lucide-react";
import { api, DocumentDetail, DocumentSummary, MailAccount, SyncJob } from "../api/client";
import { DocumentPreviewDrawer } from "../components/DocumentPreviewDrawer";

interface Props {
  onDataChanged: () => void;
}

export function DocumentsPage({ onDataChanged }: Props) {
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [accounts, setAccounts] = useState<MailAccount[]>([]);
  const [jobs, setJobs] = useState<SyncJob[]>([]);
  const [selectedDoc, setSelectedDoc] = useState<DocumentDetail | null>(null);
  const [showManualUpload, setShowManualUpload] = useState(false);

  const [regionFilter, setRegionFilter] = useState("all");
  const [sourceFilter, setSourceFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [syncQuery, setSyncQuery] = useState("");
  const [maxMessages, setMaxMessages] = useState(100);
  const [fullResync, setFullResync] = useState(true);
  const [busyMsg, setBusyMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const loadAll = async () => {
    try {
      const [d, a, j] = await Promise.all([
        api.listDocuments({ region: regionFilter, source_type: sourceFilter, search }),
        api.listMailAccounts(),
        api.listSyncJobs(),
      ]);
      setDocs(d);
      setAccounts(a);
      setJobs(j);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Failed to load documents");
    }
  };

  useEffect(() => {
    loadAll();
  }, [regionFilter, sourceFilter]);

  useEffect(() => {
    const active = jobs.some((j) => j.status === "pending" || j.status === "running");
    if (!active) return;
    const t = setInterval(() => {
      loadAll();
      onDataChanged();
    }, 2500);
    return () => clearInterval(t);
  }, [jobs]);

  const handleConnectGmail = async () => {
    setErrMsg(null);
    try {
      const { auth_url } = await api.getGmailAuthUrl();
      window.location.href = auth_url;
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Failed to start Gmail OAuth");
    }
  };

  const handleSync = async (accountId: string) => {
    setErrMsg(null);
    setBusyMsg("Starting Gmail sync & graph version resolution...");
    try {
      await api.triggerSync(accountId, syncQuery, maxMessages, fullResync);
      await loadAll();
      setBusyMsg(null);
    } catch (e) {
      setBusyMsg(null);
      setErrMsg(e instanceof Error ? e.message : "Sync failed");
    }
  };

  const handleUpload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setErrMsg(null);
    setBusyMsg(`Ingesting & resolving versions for ${files.length} file(s)...`);
    try {
      await api.uploadDocuments(files);
      await loadAll();
      onDataChanged();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setBusyMsg(null);
    }
  };

  const handlePreview = async (id: string) => {
    try {
      const detail = await api.getDocument(id);
      setSelectedDoc(detail);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Failed to load preview");
    }
  };

  const handleDelete = async (id: string) => {
    await api.deleteDocument(id);
    await loadAll();
    onDataChanged();
  };

  const handleClearAll = async () => {
    if (
      !window.confirm(
        "Clear all stored emails, attachments, tables, knowledge graph, and briefs? Your Gmail connection will stay linked so you can run a fresh Sync right away."
      )
    ) {
      return;
    }
    setErrMsg(null);
    setBusyMsg("Clearing all stored emails, documents, tables, and graph data...");
    try {
      const res = await api.clearAllData();
      setSelectedDoc(null);
      await loadAll();
      onDataChanged();
      setBusyMsg(
        `Cleared ${res.cleared_documents} stored document(s) and reset sync history. Click "Sync Mailbox Now" to load fresh emails.`
      );
    } catch (e) {
      setBusyMsg(null);
      setErrMsg(e instanceof Error ? e.message : "Failed to clear stored data");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Mail Sync & Ingested Knowledge</h1>
          <p className="text-sm text-slate-500">
            Connect your mailbox to automatically discover, ingest, and version-resolve emails and their attachments.
          </p>
        </div>
        <button
          onClick={handleClearAll}
          className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3.5 py-2 text-xs font-semibold text-red-700 hover:bg-red-50"
        >
          <Trash2 className="h-3.5 w-3.5" />
          Clear All Mails & Reset
        </button>
      </div>

      {errMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span className="break-all">{errMsg}</span>
        </div>
      )}
      {busyMsg && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-xs font-medium text-indigo-800">
          {busyMsg}
        </div>
      )}

      {/* Primary Mail Connection Card */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span className="rounded-lg bg-indigo-50 p-2 text-indigo-600">
              <Mail className="h-4 w-4" />
            </span>
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Connected Mailbox (Autonomous Sync)</h2>
              <p className="text-xs text-slate-500">
                Agent pulls emails & attachments incrementally via Gmail API and automatically supersedes old drafts.
              </p>
            </div>
          </div>
          <button
            onClick={handleConnectGmail}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            Connect Gmail (OAuth)
          </button>
        </div>

        {accounts.length === 0 ? (
          <p className="mt-4 rounded-lg border border-slate-100 bg-slate-50 px-4 py-3 text-xs text-slate-600">
            No Gmail account connected yet. Set <code className="rounded bg-white px-1">GOOGLE_CLIENT_ID</code> and{" "}
            <code className="rounded bg-white px-1">GOOGLE_CLIENT_SECRET</code> in{" "}
            <code className="rounded bg-white px-1">backend/.env</code> (redirect URI:{" "}
            <code className="rounded bg-white px-1">http://localhost:8005/api/mail/gmail/callback</code>), then click{" "}
            <strong>Connect Gmail (OAuth)</strong>.
          </p>
        ) : (
          <div className="mt-4 space-y-3">
            {accounts.map((acc) => (
              <div key={acc.id} className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-900">
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                      {acc.email_address}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Last synced: {acc.last_synced_at ? new Date(acc.last_synced_at).toLocaleString() : "Never"}
                    </div>
                  </div>
                  <button
                    onClick={() => handleSync(acc.id)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-white px-3.5 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-50"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    Sync Mailbox Now
                  </button>
                </div>
                <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <input
                    type="text"
                    value={syncQuery}
                    onChange={(e) => setSyncQuery(e.target.value)}
                    placeholder='Optional Gmail filter (e.g. "China OR India OR HCP OR Inventory OR has:attachment")'
                    className="sm:col-span-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  />
                  <input
                    type="number"
                    min={1}
                    max={5000}
                    value={maxMessages}
                    onChange={(e) => setMaxMessages(Number(e.target.value))}
                    className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  />
                </div>
                <p className="mt-1.5 text-[11px] text-slate-500">
                  Tip: Use a Gmail search filter above (e.g. <code className="rounded bg-white px-1">China OR HCP OR Inventory</code>) to avoid pulling unrelated personal newsletters.
                </p>
                <label className="mt-2 inline-flex items-center gap-2 text-[11px] text-slate-600">
                  <input
                    type="checkbox"
                    checked={fullResync}
                    onChange={(e) => setFullResync(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  Full Backfill (pull existing mailbox history instead of only new messages since last sync)
                </label>
              </div>
            ))}
          </div>
        )}

        {jobs.length > 0 && (
          <div className="mt-4 space-y-2 border-t border-slate-100 pt-3">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Recent Sync Jobs
            </div>
            {jobs.slice(0, 3).map((j) => (
              <div key={j.id} className="rounded-lg bg-slate-50 px-3 py-2 text-xs">
                <div className="flex items-center justify-between font-medium">
                  <span>Status: {j.status}</span>
                  <span>
                    {j.processed_count}/{j.total_estimated || "?"} msgs ({j.new_attachments_count} attachments)
                  </span>
                </div>
                {j.error_message && <p className="mt-1 text-[11px] text-red-600">{j.error_message}</p>}
              </div>
            ))}
          </div>
        )}

        {/* Secondary Collapsible Testing / Ad-Hoc Upload */}
        <div className="mt-4 border-t border-slate-100 pt-3">
          <button
            onClick={() => setShowManualUpload((v) => !v)}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-slate-800"
          >
            {showManualUpload ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
            Testing & Ad-Hoc Local Upload (Optional)
          </button>
          {showManualUpload && (
            <label className="mt-3 flex cursor-pointer items-center justify-center gap-3 rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 text-xs hover:border-indigo-400">
              <Upload className="h-4 w-4 text-slate-400" />
              <span className="font-medium text-slate-700">
                Select local .eml, .msg, .pdf, .xlsx, .pptx, .docx, .csv, or .txt files
              </span>
              <input
                type="file"
                multiple
                accept=".pdf,.xlsx,.xls,.pptx,.ppt,.docx,.doc,.eml,.msg,.csv,.txt"
                className="hidden"
                onChange={(e) => handleUpload(e.target.files)}
              />
            </label>
          )}
        </div>
      </div>

      {/* Filters & Versioned Document Table */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <div className="relative flex-1 min-w-[200px]">
            <Search className="absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && loadAll()}
              placeholder="Search emails, attachments, or text (Enter)..."
              className="w-full rounded-lg border border-slate-200 py-2 pl-8 pr-3 text-xs"
            />
          </div>
          <select
            value={regionFilter}
            onChange={(e) => setRegionFilter(e.target.value)}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs"
          >
            <option value="all">All Regions</option>
            <option value="China">China</option>
            <option value="APAC">APAC</option>
            <option value="Japan">Japan</option>
            <option value="India">India</option>
            <option value="EMEA">EMEA</option>
            <option value="North America">North America</option>
            <option value="LATAM">LATAM</option>
            <option value="unknown">Unknown</option>
          </select>
          <select
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs"
          >
            <option value="all">All Sources</option>
            <option value="email">Emails</option>
            <option value="attachment">Email Attachments</option>
            <option value="manual_upload">Ad-Hoc Uploads</option>
          </select>
          <button
            onClick={loadAll}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            Refresh
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-xs">
            <thead className="bg-slate-50 text-left font-semibold text-slate-600">
              <tr>
                <th className="px-3 py-2.5">Email / Attachment</th>
                <th className="px-3 py-2.5">Version</th>
                <th className="px-3 py-2.5">Region</th>
                <th className="px-3 py-2.5">Period</th>
                <th className="px-3 py-2.5">Categories</th>
                <th className="px-3 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {docs.map((d) => {
                const isLatest = d.is_latest !== false;
                return (
                  <tr key={d.id} className={`hover:bg-slate-50/70 ${!isLatest ? "opacity-65 bg-slate-50/40" : ""}`}>
                    <td className="px-3 py-2.5">
                      <div className="flex items-center gap-2 font-medium text-slate-900">
                        <span className="truncate max-w-xs">{d.filename}</span>
                        {d.is_sample && (
                          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                            SAMPLE
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {d.doc_type} · {d.source_type}
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      {d.source_type === "email" ? (
                        <span className="rounded bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-blue-700">
                          Email
                        </span>
                      ) : isLatest ? (
                        <span className="inline-flex items-center gap-1 rounded bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
                          <GitBranch className="h-3 w-3" />
                          Latest (v{d.version_number || 1})
                        </span>
                      ) : (
                        <span
                          title={d.supersession_reason || "Superseded by newer version"}
                          className="rounded bg-slate-200 px-2 py-0.5 text-[10px] font-medium text-slate-600 line-through"
                        >
                          Superseded (v{d.version_number || 1})
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-slate-700">{d.region}</td>
                    <td className="px-3 py-2.5 text-slate-700">{d.reporting_period}</td>
                    <td className="px-3 py-2.5">
                      <div className="flex flex-wrap gap-1">
                        {(d.categories || []).slice(0, 2).map((c) => (
                          <span key={c} className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-700">
                            {c}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          onClick={() => handlePreview(d.id)}
                          className="rounded border border-slate-200 p-1 text-slate-600 hover:bg-slate-100"
                          title="Preview extracted content"
                        >
                          <Eye className="h-3.5 w-3.5" />
                        </button>
                        <button
                          onClick={() => handleDelete(d.id)}
                          className="rounded border border-slate-200 p-1 text-red-600 hover:bg-red-50"
                          title="Delete"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {docs.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-3 py-8 text-center text-slate-500">
                    No emails or attachments ingested yet. Connect Gmail or load the sample pack from the Dashboard.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <DocumentPreviewDrawer
        doc={selectedDoc}
        onClose={() => setSelectedDoc(null)}
        onSelectDocId={handlePreview}
      />
    </div>
  );
}
