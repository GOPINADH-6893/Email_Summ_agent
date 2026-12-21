import { useState } from "react";
import { Send, Bot, User, FileSearch, Wrench } from "lucide-react";
import { api, Citation, DocumentDetail, MeetingBriefDetail, ToolTrace } from "../api/client";
import { DocumentPreviewDrawer } from "../components/DocumentPreviewDrawer";

interface MessageItem {
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  tool_trace?: ToolTrace[];
}

interface Props {
  activeBrief: MeetingBriefDetail | null;
}

const STARTER_QUESTIONS = [
  "Why has China sales value declined?",
  "What were the major inventory concerns?",
  "What did the regional team mention about HCP engagement?",
  "Show me the original email discussing inventory concerns",
];

export function ChatPage({ activeBrief }: Props) {
  const [region, setRegion] = useState(activeBrief?.region || "China");
  const [threadId, setThreadId] = useState<string | null>(activeBrief?.thread_id || null);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [previewDoc, setPreviewDoc] = useState<DocumentDetail | null>(null);

  const sendQuestion = async (qText: string) => {
    const q = qText.trim();
    if (!q || loading) return;
    setInput("");
    setMessages((prev) => [...prev, { role: "user", content: q }]);
    setLoading(true);
    try {
      const res = await api.askDocuments({
        question: q,
        thread_id: threadId,
        region,
        reporting_period: activeBrief?.reporting_period || "latest",
        brief_id: activeBrief?.id || null,
      });
      setThreadId(res.thread_id);
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: res.answer,
          citations: res.citations,
          tool_trace: res.tool_trace,
        },
      ]);
    } catch (e) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: `Error: ${e instanceof Error ? e.message : "Failed to query agent"}`,
        },
      ]);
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

  return (
    <div className="flex h-[calc(100vh-8rem)] flex-col space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Ask Your Documents</h1>
          <p className="text-sm text-slate-500">
            Conversational LangGraph agent with PostgreSQL thread memory and source-verified citations.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={region}
            onChange={(e) => setRegion(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="China">Region: China</option>
            <option value="Japan">Region: Japan</option>
            <option value="India">Region: India</option>
            <option value="APAC">Region: APAC</option>
            <option value="EMEA">Region: EMEA</option>
            <option value="North America">Region: North America</option>
            <option value="LATAM">Region: LATAM</option>
            <option value="All">All Regions</option>
          </select>
          {threadId && (
            <span className="rounded-lg bg-slate-100 px-2.5 py-1.5 font-mono text-[11px] text-slate-600">
              Memory Thread: {threadId.slice(0, 14)}...
            </span>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
        {messages.length === 0 && (
          <div className="flex h-full flex-col items-center justify-center text-center">
            <FileSearch className="h-10 w-10 text-indigo-400" />
            <h3 className="mt-3 text-sm font-semibold text-slate-800">
              Ask follow-up questions across all synced emails & attachments
            </h3>
            <div className="mt-4 flex max-w-xl flex-wrap justify-center gap-2">
              {STARTER_QUESTIONS.map((q) => (
                <button
                  key={q}
                  onClick={() => sendQuestion(q)}
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-700 hover:border-indigo-300 hover:bg-indigo-50"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m, idx) => (
          <div
            key={idx}
            className={`flex gap-3 ${m.role === "user" ? "justify-end" : "justify-start"}`}
          >
            <div
              className={`max-w-3xl rounded-2xl px-4 py-3 text-xs leading-relaxed ${
                m.role === "user"
                  ? "bg-indigo-600 text-white"
                  : "border border-slate-200 bg-slate-50 text-slate-800"
              }`}
            >
              <div className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold opacity-80">
                {m.role === "user" ? <User className="h-3.5 w-3.5" /> : <Bot className="h-3.5 w-3.5" />}
                {m.role === "user" ? "You" : "Meeting Prep Agent"}
              </div>
              <div className="whitespace-pre-wrap">{m.content}</div>

              {m.citations && m.citations.length > 0 && (
                <div className="mt-3 border-t border-slate-200 pt-2">
                  <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Supporting References
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {m.citations.map((c, cIdx) => (
                      <button
                        key={`${c.document_id}-${cIdx}`}
                        onClick={() => openCitation(c.document_id)}
                        className="rounded border border-indigo-200 bg-white px-2 py-1 text-[11px] font-medium text-indigo-700 hover:bg-indigo-50"
                      >
                        {c.filename} ({c.location_label})
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {m.tool_trace && m.tool_trace.length > 0 && (
                <details className="mt-2 text-[11px] text-slate-500">
                  <summary className="inline-flex cursor-pointer items-center gap-1 font-medium">
                    <Wrench className="h-3 w-3" />
                    Tools used ({m.tool_trace.length})
                  </summary>
                  <div className="mt-1 space-y-1 font-mono text-[10px]">
                    {m.tool_trace.map((t, ti) => (
                      <div key={ti}>
                        {t.tool}: {t.result_summary}
                      </div>
                    ))}
                  </div>
                </details>
              )}
            </div>
          </div>
        ))}
        {loading && (
          <div className="text-xs font-medium text-indigo-600">
            Agent is querying tools, Pandas tables, and emails...
          </div>
        )}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendQuestion(input);
        }}
        className="flex gap-2"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about sales changes, inventory, HCP insights, or original emails..."
          className="flex-1 rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs shadow-xs focus:border-indigo-400 focus:outline-none"
        />
        <button
          type="submit"
          disabled={loading || !input.trim()}
          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-5 py-3 text-xs font-semibold text-white shadow-xs hover:bg-indigo-700 disabled:opacity-50"
        >
          <Send className="h-3.5 w-3.5" />
          Ask
        </button>
      </form>

      <DocumentPreviewDrawer
        doc={previewDoc}
        onClose={() => setPreviewDoc(null)}
        onSelectDocId={openCitation}
      />
    </div>
  );
}
