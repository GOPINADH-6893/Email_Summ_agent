import { useEffect, useState } from "react";
import { LayoutDashboard, Mail, Presentation, MessageSquareText, GitFork } from "lucide-react";
import { api, DashboardStats, MeetingBriefDetail } from "./api/client";
import { DashboardPage } from "./pages/DashboardPage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { GraphExplorerPage } from "./pages/GraphExplorerPage";
import { MeetingPrepPage } from "./pages/MeetingPrepPage";
import { ChatPage } from "./pages/ChatPage";

type Tab = "dashboard" | "documents" | "graph" | "prep" | "chat";

export function App() {
  const [tab, setTab] = useState<Tab>(() => {
    if (window.location.pathname.includes("documents")) return "documents";
    return "dashboard";
  });
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loadingSample, setLoadingSample] = useState(false);
  const [selectedBriefId, setSelectedBriefId] = useState<string | null>(null);
  const [activeBriefForChat, setActiveBriefForChat] = useState<MeetingBriefDetail | null>(null);

  const refreshDashboard = async () => {
    try {
      const data = await api.getDashboard();
      setStats(data);
    } catch {
      // backend may still be starting
    }
  };

  useEffect(() => {
    refreshDashboard();
  }, []);

  const handleLoadSample = async () => {
    setLoadingSample(true);
    try {
      await api.loadSampleData();
      await refreshDashboard();
    } finally {
      setLoadingSample(false);
    }
  };

  const handleClearSample = async () => {
    setLoadingSample(true);
    try {
      await api.clearSampleData();
      await refreshDashboard();
    } finally {
      setLoadingSample(false);
    }
  };

  const navItems: Array<{ id: Tab; label: string; icon: typeof LayoutDashboard }> = [
    { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
    { id: "documents", label: "Mail & Knowledge", icon: Mail },
    { id: "graph", label: "Relationship Graph", icon: GitFork },
    { id: "prep", label: "Meeting Preparation", icon: Presentation },
    { id: "chat", label: "Ask Your Documents", icon: MessageSquareText },
  ];

  return (
    <div className="flex min-h-screen bg-slate-50">
      <aside className="w-64 shrink-0 border-r border-slate-200 bg-white px-4 py-6">
        <div className="mb-8 px-2">
          <div className="text-xs font-bold uppercase tracking-wider text-indigo-600">
            LangGraph Agent
          </div>
          <div className="text-lg font-bold text-slate-900">Meeting Prep AI</div>
        </div>
        <nav className="space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                onClick={() => setTab(item.id)}
                className={`flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-xs font-semibold transition ${
                  active
                    ? "bg-indigo-50 text-indigo-700"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`}
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </button>
            );
          })}
        </nav>
      </aside>

      <main className="flex-1 p-6 lg:p-8 overflow-y-auto">
        {tab === "dashboard" && (
          <DashboardPage
            stats={stats}
            loading={loadingSample}
            onLoadSample={handleLoadSample}
            onClearSample={handleClearSample}
            onNavigate={(t) => setTab(t)}
            onOpenBrief={(id) => {
              setSelectedBriefId(id);
              setTab("prep");
            }}
          />
        )}
        {tab === "documents" && <DocumentsPage onDataChanged={refreshDashboard} />}
        {tab === "graph" && <GraphExplorerPage />}
        {tab === "prep" && (
          <MeetingPrepPage
            initialBriefId={selectedBriefId}
            onContinueInChat={(brief) => {
              setActiveBriefForChat(brief);
              setTab("chat");
            }}
          />
        )}
        {tab === "chat" && <ChatPage activeBrief={activeBriefForChat} />}
      </main>
    </div>
  );
}

export default App;
