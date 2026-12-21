export interface DashboardStats {
  total_documents: number;
  total_emails: number;
  total_tables: number;
  connected_accounts: number;
  llm_configured: boolean;
  documents_by_region: Record<string, number>;
  recent_uploads: DocumentSummary[];
  recent_briefs: BriefSummary[];
}

export interface DocumentSummary {
  id: string;
  filename: string;
  file_type?: string;
  source_type: string;
  region: string;
  reporting_period: string;
  doc_type: string;
  data_category?: string;
  categories?: string[];
  metrics?: string[];
  status: string;
  parent_email_id?: string | null;
  thread_id?: string | null;
  version_number?: number;
  is_latest?: boolean;
  superseded_by_doc_id?: string | null;
  supersession_reason?: string | null;
  is_sample: boolean;
  created_at: string;
}

export interface DocumentDetail extends DocumentSummary {
  error_message?: string | null;
  extracted_text: string;
  email_metadata?: {
    subject: string;
    sender: string;
    recipients: string[];
    cc: string[];
    sent_at: string | null;
    thread_id: string | null;
    body_text: string;
  } | null;
  tables: Array<{
    id: string;
    location_label: string;
    table_name: string;
    units: string;
    currency: string;
    columns: string[];
    rows: Array<Record<string, unknown>>;
    row_count: number;
  }>;
  attachments: Array<{
    id: string;
    filename: string;
    file_type: string;
    doc_type: string;
  }>;
}

export interface MailAccount {
  id: string;
  provider: string;
  email_address: string;
  last_synced_at: string | null;
  has_cursor: boolean;
  created_at: string;
}

export interface SyncJob {
  id: string;
  account_id: string;
  status: string;
  query_filter: string;
  total_estimated: number;
  processed_count: number;
  new_emails_count: number;
  new_attachments_count: number;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
}

export interface BriefSummary {
  id: string;
  region: string;
  reporting_period: string;
  meeting_context: string;
  thread_id: string;
  created_at: string;
}

export interface BriefSection {
  summary: string;
  key_points: string[];
  sources: string[];
}

export interface Citation {
  document_id: string;
  filename: string;
  location_label: string;
  source_type: string;
  reporting_period: string;
  region: string;
  is_sample?: boolean;
}

export interface CorrelatedInsight {
  epistemic_type: "VERIFIED_FACT" | "SOURCE_REPORTED_EXPLANATION" | "AI_INTERPRETATION" | string;
  observation: string;
  supporting_sources: string[];
}

export interface ToolTrace {
  tool: string;
  args: Record<string, unknown>;
  result_summary: string;
}

export interface MeetingBriefDetail extends BriefSummary {
  sections: Record<string, BriefSection>;
  correlated_insights: CorrelatedInsight[];
  citations: Citation[];
  verification_warnings: string[];
  tool_trace: ToolTrace[];
}

export interface ChatResponse {
  thread_id: string;
  region: string;
  answer: string;
  citations: Citation[];
  correlated_insights: CorrelatedInsight[];
  tool_trace: ToolTrace[];
}

export interface GraphNodeItem {
  id: string;
  node_type: "Person" | "Thread" | "Email" | "Document" | "Entity" | string;
  label: string;
  ref_id?: string | null;
  is_latest: boolean;
  version_number: number;
  region: string;
  reporting_period: string;
}

export interface GraphEdgeItem {
  source: string;
  target: string;
  edge_type: string;
  reason?: string;
}

export interface GraphSubgraph {
  nodes: GraphNodeItem[];
  edges: GraphEdgeItem[];
  stats: {
    total_nodes: number;
    total_edges: number;
    superseded_count: number;
    conflict_count: number;
  };
}

const API_BASE = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getDashboard: () => request<DashboardStats>("/dashboard"),
  loadSampleData: () => request<{ loaded: number }>("/documents/load-sample", { method: "POST" }),
  clearSampleData: () => request<{ cleared: number }>("/documents/clear-samples", { method: "DELETE" }),
  clearAllData: () =>
    request<{ cleared_documents: number; sync_cursors_reset: boolean }>("/documents/clear", { method: "POST" }),
  listDocuments: (params: Record<string, string>) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
    return request<DocumentSummary[]>(`/documents${qs ? `?${qs}` : ""}`);
  },
  getDocument: (id: string) => request<DocumentDetail>(`/documents/${id}`),
  deleteDocument: (id: string) => request<{ deleted: boolean }>(`/documents/${id}`, { method: "DELETE" }),
  uploadDocuments: async (files: FileList | File[]) => {
    const fd = new FormData();
    Array.from(files).forEach((f) => fd.append("files", f));
    return request<{ uploaded: number; documents: DocumentSummary[] }>("/documents/upload", {
      method: "POST",
      body: fd,
    });
  },
  listMailAccounts: () => request<MailAccount[]>("/mail/accounts"),
  getGmailAuthUrl: () => request<{ auth_url: string }>("/mail/gmail/auth-url"),
  triggerSync: (account_id: string, query_filter: string, max_messages: number, full_resync = false) =>
    request<{ job_id: string; status: string }>("/mail/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id, query_filter, max_messages, full_resync }),
    }),
  listSyncJobs: () => request<SyncJob[]>("/mail/sync-jobs"),
  generateBrief: (payload: {
    region: string;
    reporting_period: string;
    meeting_context: string;
    prompt: string;
    focus_categories?: string[];
  }) =>
    request<MeetingBriefDetail>("/agent/brief", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  listBriefs: () => request<BriefSummary[]>("/agent/briefs"),
  getBrief: (id: string) => request<MeetingBriefDetail>(`/agent/briefs/${id}`),
  askDocuments: (payload: {
    question: string;
    thread_id?: string | null;
    region: string;
    reporting_period: string;
    brief_id?: string | null;
    focus_categories?: string[];
  }) =>
    request<ChatResponse>("/agent/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  getGraph: (region = "") => request<GraphSubgraph>(`/graph${region ? `?region=${encodeURIComponent(region)}` : ""}`),
  rebuildGraph: () => request<{ rebuilt_documents: number }>("/graph/rebuild", { method: "POST" }),
};
