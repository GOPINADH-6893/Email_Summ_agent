import { useEffect, useMemo, useState } from "react";
import { GitFork, RefreshCw, Eye, AlertTriangle, CheckCircle2 } from "lucide-react";
import { api, DocumentDetail, GraphNodeItem, GraphSubgraph } from "../api/client";
import { DocumentPreviewDrawer } from "../components/DocumentPreviewDrawer";

const LAYER_ORDER = ["Person", "Email", "Thread", "Document", "Entity"];

export function GraphExplorerPage() {
  const [region, setRegion] = useState("All");
  const [graph, setGraph] = useState<GraphSubgraph | null>(null);
  const [selectedNode, setSelectedNode] = useState<GraphNodeItem | null>(null);
  const [previewDoc, setPreviewDoc] = useState<DocumentDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const loadGraph = async () => {
    setLoading(true);
    setErr(null);
    try {
      const data = await api.getGraph(region === "All" ? "" : region);
      setGraph(data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load knowledge graph");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadGraph();
  }, [region]);

  const handleRebuild = async () => {
    setLoading(true);
    setErr(null);
    try {
      await api.rebuildGraph();
      await loadGraph();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to rebuild knowledge graph");
    } finally {
      setLoading(false);
    }
  };

  // Compute deterministic layered SVG positions (People -> Emails -> Threads -> Documents -> Entities)
  const layout = useMemo(() => {
    if (!graph) return { positions: new Map<string, { x: number; y: number }>(), width: 960, height: 520 };
    const groups: Record<string, GraphNodeItem[]> = {};
    LAYER_ORDER.forEach((t) => (groups[t] = []));
    graph.nodes.forEach((n) => {
      const key = LAYER_ORDER.includes(n.node_type) ? n.node_type : "Entity";
      groups[key].push(n);
    });

    const maxPerCol = Math.max(1, ...Object.values(groups).map((g) => g.length));
    const width = 1040;
    const height = Math.max(460, maxPerCol * 72 + 80);
    const positions = new Map<string, { x: number; y: number }>();

    LAYER_ORDER.forEach((layer, colIdx) => {
      const items = groups[layer];
      const x = 110 + colIdx * 205;
      const stepY = height / (items.length + 1);
      items.forEach((item, idx) => {
        positions.set(item.id, { x, y: (idx + 1) * stepY });
      });
    });
    return { positions, width, height };
  }, [graph]);

  const nodeColor = (n: GraphNodeItem) => {
    if (n.node_type === "Person") return { fill: "#eff6ff", stroke: "#3b82f6", text: "#1d4ed8" };
    if (n.node_type === "Email") return { fill: "#eef2ff", stroke: "#6366f1", text: "#4338ca" };
    if (n.node_type === "Thread") return { fill: "#f5f3ff", stroke: "#8b5cf6", text: "#6d28d9" };
    if (n.node_type === "Document") {
      return n.is_latest
        ? { fill: "#ecfdf5", stroke: "#10b981", text: "#047857" }
        : { fill: "#f1f5f9", stroke: "#94a3b8", text: "#64748b" };
    }
    return { fill: "#fffbeb", stroke: "#f59e0b", text: "#b45309" };
  };

  const edgeColor = (etype: string) => {
    if (etype === "SUPERSEDES") return "#10b981";
    if (etype === "CONFLICTS_WITH") return "#ef4444";
    if (etype === "SAME_CONTENT_AS") return "#f59e0b";
    if (etype === "HAS_ATTACHMENT") return "#6366f1";
    return "#cbd5e1";
  };

  const openRefDoc = async (refId?: string | null) => {
    if (!refId) return;
    try {
      const detail = await api.getDocument(refId);
      setPreviewDoc(detail);
    } catch {
      // ignore
    }
  };

  const connectedEdges = useMemo(() => {
    if (!selectedNode || !graph) return [];
    return graph.edges.filter((e) => e.source === selectedNode.id || e.target === selectedNode.id);
  }, [selectedNode, graph]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Email & Attachment Knowledge Graph</h1>
          <p className="text-sm text-slate-500">
            Visualizes relationships across senders, emails, threads, latest attachments, superseded drafts, and conflicts.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <select
            value={region}
            onChange={(e) => setRegion(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs"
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
          <button
            onClick={handleRebuild}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Rebuild & Resolve Versions
          </button>
        </div>
      </div>

      {err && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">
          {err}
        </div>
      )}

      {graph && (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs shadow-xs">
            <div className="text-slate-500">Graph Nodes</div>
            <div className="mt-1 text-xl font-bold text-slate-900">{graph.stats.total_nodes}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs shadow-xs">
            <div className="text-slate-500">Relationships (Edges)</div>
            <div className="mt-1 text-xl font-bold text-slate-900">{graph.stats.total_edges}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs shadow-xs">
            <div className="flex items-center gap-1 text-slate-500">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              Superseded Old Docs
            </div>
            <div className="mt-1 text-xl font-bold text-emerald-700">{graph.stats.superseded_count}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs shadow-xs">
            <div className="flex items-center gap-1 text-slate-500">
              <AlertTriangle className="h-3.5 w-3.5 text-red-500" />
              Metric Conflicts
            </div>
            <div className="mt-1 text-xl font-bold text-red-600">{graph.stats.conflict_count}</div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-4">
        <div className="lg:col-span-3 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
            <div className="flex flex-wrap items-center gap-3">
              <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-blue-500" /> Person</span>
              <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-indigo-500" /> Email</span>
              <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-violet-500" /> Thread</span>
              <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-emerald-500" /> Latest Doc</span>
              <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-slate-400" /> Superseded Doc</span>
              <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-amber-500" /> Entity</span>
            </div>
            <span className="text-slate-400">Click any node to inspect edges & versions</span>
          </div>

          {!graph || graph.nodes.length === 0 ? (
            <div className="flex h-80 flex-col items-center justify-center gap-3 text-xs text-slate-500">
              <GitFork className="h-8 w-8 text-slate-300" />
              <p>
                No graph nodes found{region !== "All" ? ` for ${region}` : ""}. Click{" "}
                <strong>Rebuild &amp; Resolve Versions</strong> to build relationships from stored emails &amp; attachments.
              </p>
              <div className="flex items-center gap-2">
                {region !== "All" && (
                  <button
                    onClick={() => setRegion("All")}
                    className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-100"
                  >
                    Show All Regions
                  </button>
                )}
                <button
                  onClick={handleRebuild}
                  disabled={loading}
                  className="rounded-lg bg-indigo-600 px-3 py-1.5 font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  Rebuild Knowledge Graph Now
                </button>
              </div>
            </div>
          ) : (
            <div className="overflow-auto rounded-lg border border-slate-100 bg-slate-50/50">
              <svg width={layout.width} height={layout.height} className="block">
                <defs>
                  <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#94a3b8" />
                  </marker>
                </defs>
                {LAYER_ORDER.map((col, idx) => (
                  <text key={col} x={110 + idx * 205} y={24} textAnchor="middle" fontSize="11" fontWeight="700" fill="#64748b">
                    {col.toUpperCase()}
                  </text>
                ))}

                {graph.edges.map((e, i) => {
                  const p1 = layout.positions.get(e.source);
                  const p2 = layout.positions.get(e.target);
                  if (!p1 || !p2) return null;
                  const stroke = edgeColor(e.edge_type);
                  const isSpecial = ["SUPERSEDES", "CONFLICTS_WITH", "SAME_CONTENT_AS"].includes(e.edge_type);
                  return (
                    <g key={`${e.source}-${e.target}-${e.edge_type}-${i}`}>
                      <line
                        x1={p1.x}
                        y1={p1.y}
                        x2={p2.x}
                        y2={p2.y}
                        stroke={stroke}
                        strokeWidth={isSpecial ? 2.4 : 1.3}
                        strokeDasharray={e.edge_type === "SUPERSEDES" ? "5 3" : undefined}
                        opacity={0.85}
                        markerEnd="url(#arrow)"
                      />
                      {isSpecial && (
                        <text
                          x={(p1.x + p2.x) / 2}
                          y={(p1.y + p2.y) / 2 - 4}
                          textAnchor="middle"
                          fontSize="9"
                          fontWeight="700"
                          fill={stroke}
                        >
                          {e.edge_type}
                        </text>
                      )}
                    </g>
                  );
                })}

                {graph.nodes.map((n) => {
                  const pos = layout.positions.get(n.id);
                  if (!pos) return null;
                  const col = nodeColor(n);
                  const isSelected = selectedNode?.id === n.id;
                  const shortLabel = n.label.length > 22 ? `${n.label.slice(0, 20)}..` : n.label;
                  return (
                    <g
                      key={n.id}
                      transform={`translate(${pos.x - 84}, ${pos.y - 20})`}
                      className="cursor-pointer"
                      onClick={() => setSelectedNode(n)}
                    >
                      <rect
                        width={168}
                        height={40}
                        rx={8}
                        fill={col.fill}
                        stroke={isSelected ? "#1e293b" : col.stroke}
                        strokeWidth={isSelected ? 2.5 : 1.5}
                        strokeDasharray={n.node_type === "Document" && !n.is_latest ? "4 2" : undefined}
                      />
                      <text x={84} y={17} textAnchor="middle" fontSize="10" fontWeight="700" fill={col.text}>
                        {shortLabel}
                      </text>
                      <text x={84} y={31} textAnchor="middle" fontSize="9" fill="#64748b">
                        {n.node_type === "Document"
                          ? `${n.is_latest ? "LATEST" : "SUPERSEDED"} v${n.version_number}`
                          : n.node_type}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>
          )}
        </div>

        {/* Node & Version Inspector */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
          <h2 className="text-sm font-semibold text-slate-900">Node Inspector</h2>
          {!selectedNode ? (
            <p className="text-xs text-slate-500">
              Select a node on the graph to view its incoming/outgoing relationships, version status, and document preview.
            </p>
          ) : (
            <div className="space-y-3 text-xs">
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-[10px] font-bold uppercase text-indigo-600">{selectedNode.node_type}</div>
                <div className="mt-1 font-semibold text-slate-900 break-words">{selectedNode.label}</div>
                {selectedNode.node_type === "Document" && (
                  <div className="mt-1.5">
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                        selectedNode.is_latest ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-700"
                      }`}
                    >
                      {selectedNode.is_latest ? `Active Latest (v${selectedNode.version_number})` : `Superseded (v${selectedNode.version_number})`}
                    </span>
                  </div>
                )}
              </div>

              {(selectedNode.node_type === "Document" || selectedNode.node_type === "Email") && selectedNode.ref_id && (
                <button
                  onClick={() => openRefDoc(selectedNode.ref_id)}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  <Eye className="h-3.5 w-3.5" />
                  Inspect Full Content & Tables
                </button>
              )}

              <div>
                <div className="mb-1.5 text-[11px] font-semibold uppercase text-slate-500">
                  Connected Edges ({connectedEdges.length})
                </div>
                <div className="max-h-72 space-y-1.5 overflow-y-auto">
                  {connectedEdges.map((e, idx) => (
                    <div key={idx} className="rounded border border-slate-100 bg-slate-50 p-2 text-[11px]">
                      <span className="font-bold text-slate-800">{e.edge_type}</span>
                      {e.reason && <p className="mt-0.5 text-slate-600">{e.reason}</p>}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      <DocumentPreviewDrawer
        doc={previewDoc}
        onClose={() => setPreviewDoc(null)}
        onSelectDocId={(id) => openRefDoc(id)}
      />
    </div>
  );
}
