import { X, Download, Mail, Table as TableIcon, Paperclip } from "lucide-react";
import { DocumentDetail } from "../api/client";

interface Props {
  doc: DocumentDetail | null;
  onClose: () => void;
  onSelectDocId: (id: string) => void;
}

export function DocumentPreviewDrawer({ doc, onClose, onSelectDocId }: Props) {
  if (!doc) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-xs">
      <div className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl">
        <div className="flex items-start justify-between border-b border-slate-200 px-6 py-4">
          <div className="min-w-0 pr-4">
            <div className="flex items-center gap-2">
              <span className="rounded bg-indigo-50 px-2 py-0.5 text-xs font-semibold uppercase text-indigo-700">
                {doc.file_type || doc.source_type}
              </span>
              <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                Region: {doc.region}
              </span>
              <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                Period: {doc.reporting_period}
              </span>
              {doc.is_sample && (
                <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-800">
                  SYNTHETIC SAMPLE
                </span>
              )}
            </div>
            <h3 className="mt-1.5 truncate text-lg font-semibold text-slate-900">{doc.filename}</h3>
            <p className="text-xs text-slate-500">{doc.doc_type}</p>
          </div>
          <div className="flex items-center gap-2">
            <a
              href={`/api/documents/${doc.id}/download`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Download className="h-3.5 w-3.5" />
              Original
            </a>
            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto p-6">
          {doc.categories && doc.categories.length > 0 && (
            <div>
              <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
                Business Categories
              </h4>
              <div className="flex flex-wrap gap-1.5">
                {doc.categories.map((cat) => (
                  <span
                    key={cat}
                    className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700"
                  >
                    {cat}
                  </span>
                ))}
              </div>
            </div>
          )}

          {doc.email_metadata && (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-600">
                <Mail className="h-4 w-4 text-indigo-600" />
                Email Conversation Metadata
              </div>
              <dl className="grid grid-cols-1 gap-1.5 text-xs sm:grid-cols-2">
                <div>
                  <dt className="text-slate-500">Subject</dt>
                  <dd className="font-medium text-slate-900">{doc.email_metadata.subject}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">From</dt>
                  <dd className="font-medium text-slate-900">{doc.email_metadata.sender}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">To</dt>
                  <dd className="text-slate-700">{doc.email_metadata.recipients.join(", ") || "—"}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Date</dt>
                  <dd className="text-slate-700">{doc.email_metadata.sent_at || "unknown"}</dd>
                </div>
              </dl>
            </div>
          )}

          {doc.attachments && doc.attachments.length > 0 && (
            <div>
              <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <Paperclip className="h-3.5 w-3.5" />
                Linked Attachments ({doc.attachments.length})
              </h4>
              <div className="flex flex-wrap gap-2">
                {doc.attachments.map((att) => (
                  <button
                    key={att.id}
                    onClick={() => onSelectDocId(att.id)}
                    className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100"
                  >
                    {att.filename} ({att.file_type})
                  </button>
                ))}
              </div>
            </div>
          )}

          {doc.tables && doc.tables.length > 0 && (
            <div className="space-y-3">
              <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <TableIcon className="h-3.5 w-3.5" />
                Extracted Structured Tables ({doc.tables.length})
              </h4>
              {doc.tables.map((t) => (
                <div key={t.id} className="overflow-hidden rounded-xl border border-slate-200">
                  <div className="flex items-center justify-between bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700">
                    <span>
                      {t.location_label} — {t.row_count} rows
                    </span>
                    <span className="text-slate-500">
                      {[t.currency, t.units].filter(Boolean).join(" / ")}
                    </span>
                  </div>
                  <div className="max-h-60 overflow-auto">
                    <table className="min-w-full divide-y divide-slate-200 text-xs">
                      <thead className="bg-slate-100">
                        <tr>
                          {t.columns.map((c) => (
                            <th key={c} className="px-2.5 py-1.5 text-left font-semibold text-slate-700">
                              {c}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 bg-white">
                        {t.rows.slice(0, 15).map((r, idx) => (
                          <tr key={idx}>
                            {t.columns.map((c) => (
                              <td key={c} className="whitespace-nowrap px-2.5 py-1 text-slate-700">
                                {String(r[c] ?? "")}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ))}
            </div>
          )}

          <div>
            <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
              Extracted Content Preview
            </h4>
            <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded-xl border border-slate-200 bg-slate-50 p-4 font-mono text-xs text-slate-800">
              {doc.extracted_text || "(No text extracted)"}
            </pre>
          </div>
        </div>
      </div>
    </div>
  );
}
