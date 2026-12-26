import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import cytoscape from "cytoscape";
import { errText, getJSON } from "../api";
import { Card, Empty, ErrorBox, Loading, MasteryBar, Notice, Pill } from "../components/ui";
import {
  DIM_ZH,
  NODE_TYPE_COLOR,
  NODE_TYPE_ZH,
  RELATION_ZH,
  masteryColor,
  masteryLabel,
} from "../labels";
import { useApp } from "../store";

interface GraphData {
  nodes: any[];
  edges: any[];
  memory_by_unit: Record<string, any>;
  legend: { node_types: string[]; relation_types: string[] };
}

const REL_COLORS: Record<string, string> = {
  prerequisite: "#4f46e5",
  related_to: "#64748b",
  related: "#64748b",
  contrast: "#db2777",
  example_of: "#0d9488",
  misconception_of: "#dc2626",
  contains: "#d97706",
  part_of: "#d97706",
  applies_to: "#0891b2",
};

type LayoutKey = "cose" | "breadthfirst" | "circle";

export default function GraphPage() {
  const { current, currentId } = useApp();
  const navigate = useNavigate();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<any>(null);

  const [data, setData] = useState<GraphData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scope, setScope] = useState<"units" | "all">("units");
  const [enabledRel, setEnabledRel] = useState<Set<string>>(new Set(["prerequisite", "related_to", "part_of"]));
  const [colorMode, setColorMode] = useState<"type" | "mastery">("mastery");
  const [layout, setLayout] = useState<LayoutKey>("cose");
  const [showEdgeLabels, setShowEdgeLabels] = useState(true);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [search, setSearch] = useState("");
  const [layoutTick, setLayoutTick] = useState(0);

  useEffect(() => {
    if (!currentId) return;
    setLoading(true);
    setError(null);
    setSelectedId(null);
    getJSON<GraphData>(`/api/courses/${currentId}/graph`)
      .then((d) => {
        setData(d);
        // 默认展示数据中实际存在的全部关系类型，避免「全部实体」模式下关系边被隐藏
        setEnabledRel(new Set<string>(d.edges.map((e) => e.relation_type)));
      })
      .catch((e) => setError(errText(e)))
      .finally(() => setLoading(false));
  }, [currentId]);

  // 全部关系类型（以当前图谱实际使用的关系类型为准，避免出现无效开关）
  const allRelations = useMemo(() => data?.legend?.relation_types || [], [data]);

  const visible = useMemo(() => {
    if (!data) return { nodes: [] as any[], edges: [] as any[] };
    const nodes = scope === "units" ? data.nodes.filter((n) => n.is_learning_unit) : data.nodes;
    const ids = new Set(nodes.map((n) => String(n.id)));
    const edges = data.edges.filter(
      (e) => enabledRel.has(e.relation_type) && ids.has(String(e.source_id)) && ids.has(String(e.target_id)),
    );
    return { nodes, edges };
  }, [data, scope, enabledRel]);

  // 渲染图
  useEffect(() => {
    if (!containerRef.current || !data) return;
    if (cyRef.current) {
      cyRef.current.destroy();
      cyRef.current = null;
    }
    const { nodes, edges } = visible;
    if (nodes.length === 0) return;

    const elements: any[] = [];
    nodes.forEach((n) => {
      const color =
        colorMode === "mastery" && n.is_learning_unit ? masteryColor(n.mastery_avg) : NODE_TYPE_COLOR[n.node_type] || "#64748b";
      elements.push({
        data: {
          id: String(n.id),
          label: n.name,
          nodeType: n.node_type,
          isUnit: !!n.is_learning_unit,
          color,
          conflict: !!n.conflict,
        },
      });
    });
    edges.forEach((e) => {
      elements.push({
        data: {
          id: `e${e.id}`,
          source: String(e.source_id),
          target: String(e.target_id),
          relation: e.relation_type,
          label: RELATION_ZH[e.relation_type] || e.relation_type,
          color: REL_COLORS[e.relation_type] || "#94a3b8",
        },
      });
    });

    const cy = cytoscape({
      container: containerRef.current,
      elements,
      style: [
        {
          selector: "node",
          style: {
            "background-color": "data(color)",
            label: "data(label)",
            color: "#1e293b",
            "font-size": 11,
            "font-weight": 600,
            "text-valign": "bottom",
            "text-halign": "center",
            "text-margin-y": 6,
            width: 26,
            height: 26,
            "border-width": 2,
            "border-color": "#ffffff",
            "text-wrap": "wrap",
            "text-max-width": 90,
            "overlay-opacity": 0,
          },
        },
        {
          selector: "node[?isUnit]",
          style: {
            width: 46,
            height: 46,
            "font-size": 14,
            "text-margin-y": 8,
            "border-width": 3,
            "border-color": "#ffffff",
          },
        },
        {
          selector: "node[?conflict]",
          style: { "border-color": "#dc2626", "border-width": 4, "border-style": "dashed" },
        },
        {
          selector: "node:selected",
          style: { "border-color": "#111827", "border-width": 4, "overlay-color": "#6366f1", "overlay-opacity": 0.12, "overlay-padding": 8 },
        },
        {
          selector: "edge",
          style: {
            width: 1.4,
            "line-color": "data(color)",
            "target-arrow-color": "data(color)",
            "target-arrow-shape": "triangle",
            "arrow-scale": 0.8,
            "curve-style": "bezier",
            opacity: 0.65,
          } as any,
        },
        {
          selector: "edge[relation = 'prerequisite']",
          style: { width: 2.6, opacity: 0.95 },
        },
        {
          selector: "edge.with-label",
          style: {
            label: "data(label)",
            "font-size": 9,
            color: "#475569",
            "text-rotation": "autorotate",
            "text-background-color": "#ffffff",
            "text-background-opacity": 0.85,
            "text-background-padding": "2px",
          } as any,
        },
      ],
      layout: { name: "preset" } as any,
      wheelSensitivity: 0.25,
      minZoom: 0.15,
      maxZoom: 3,
    });

    cy.edges().forEach((edge: any) => {
      if (showEdgeLabels && (scope === "units" || edge.data("relation") === "prerequisite")) {
        edge.addClass("with-label");
      }
    });

    const layoutOpts: any =
      layout === "cose"
        ? {
            name: "cose",
            animate: false,
            padding: 50,
            nodeRepulsion: () => 9000,
            idealEdgeLength: () => 130,
            edgeElasticity: () => 120,
            gravity: 60,
            numIter: 600,
            randomize: true,
            componentSpacing: 110,
          }
        : layout === "breadthfirst"
          ? { name: "breadthfirst", directed: true, padding: 40, spacingFactor: 1.15, animate: false, avoidOverlap: true }
          : { name: "circle", padding: 40, animate: false };
    const lay = cy.layout(layoutOpts);
    lay.run();
    cy.fit(undefined, 36);
    cy.on("tap", "node", (evt: any) => setSelectedId(Number(evt.target.id())));
    cy.on("tap", (evt: any) => {
      if (evt.target === cy) setSelectedId(null);
    });
    cyRef.current = cy;
    // 调试/自动化测试句柄（只读查看实例状态）
    (window as any).__edutraceCy = cy;

    return () => {
      if ((window as any).__edutraceCy === cy) (window as any).__edutraceCy = null;
      if (cyRef.current) {
        cyRef.current.destroy();
        cyRef.current = null;
      }
    };
  }, [data, visible, scope, layout, colorMode, showEdgeLabels, layoutTick]);

  // 搜索定位
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.nodes().removeClass("matched");
    const q = search.trim().toLowerCase();
    if (!q) return;
    const hits = cy.nodes().filter((n: any) => String(n.data("label") || "").toLowerCase().includes(q));
    if (hits.length > 0) {
      hits.addClass("matched");
      cy.style().selector("node.matched").style({ "border-color": "#f59e0b", "border-width": 5 }).update();
      cy.animate({ fit: { eles: hits, padding: 120 } }, { duration: 300 });
    }
  }, [search]);

  const selected = useMemo(() => data?.nodes.find((n) => Number(n.id) === selectedId) || null, [data, selectedId]);
  const selectedEdges = useMemo(() => {
    if (!data || selectedId === null) return [];
    return data.edges
      .filter((e) => Number(e.source_id) === selectedId || Number(e.target_id) === selectedId)
      .map((e) => {
        const outgoing = Number(e.source_id) === selectedId;
        const other = data.nodes.find((n) => Number(n.id) === Number(outgoing ? e.target_id : e.source_id));
        return { ...e, outgoing, otherName: other?.name || "?", otherId: other?.id };
      });
  }, [data, selectedId]);

  const unitNodeCount = data?.nodes.filter((n) => n.is_learning_unit).length ?? 0;
  const memoryUnits = Object.keys(data?.memory_by_unit || {}).length;

  if (!currentId) return <Empty text="请先选择课程" />;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">STEP 03 · 知识地图</div>
          <h1 className="page-title">知识图谱与掌握度叠加</h1>
          <p className="page-lead">
            节点来自多本教材融合后的通用知识实体（概念 / 方法 / 原理 / 示例 / 误区等），边表示先修、相关等关系。
            点击任意节点可查看别名、多教材表述与来源引文；切换「掌握度着色」可直接看到学习者状态在知识结构上的分布。
          </p>
        </div>
        <div className="head-actions">
          <div className="mini-stats">
            <div>
              <b>{data?.nodes.length ?? "—"}</b>
              <span>实体节点</span>
            </div>
            <div>
              <b>{unitNodeCount}</b>
              <span>知识单元</span>
            </div>
            <div>
              <b>{data?.edges.length ?? "—"}</b>
              <span>关系边</span>
            </div>
            <div>
              <b>{memoryUnits}</b>
              <span>已有记忆单元</span>
            </div>
          </div>
        </div>
      </div>

      <ErrorBox error={error} />
      {loading && <Loading text="正在加载知识图谱…" />}

      {data && (
        <div className="graph-layout">
          <div className="graph-main">
            <div className="graph-toolbar">
              <div className="tool-group">
                <span className="tool-label">节点范围</span>
                <div className="seg seg-sm">
                  <button className={scope === "units" ? "active" : ""} onClick={() => setScope("units")}>
                    仅知识单元
                  </button>
                  <button className={scope === "all" ? "active" : ""} onClick={() => setScope("all")}>
                    全部实体
                  </button>
                </div>
              </div>
              <div className="tool-group">
                <span className="tool-label">着色</span>
                <div className="seg seg-sm">
                  <button className={colorMode === "mastery" ? "active" : ""} onClick={() => setColorMode("mastery")}>
                    掌握度
                  </button>
                  <button className={colorMode === "type" ? "active" : ""} onClick={() => setColorMode("type")}>
                    实体类型
                  </button>
                </div>
              </div>
              <div className="tool-group">
                <span className="tool-label">布局</span>
                <div className="seg seg-sm">
                  <button className={layout === "cose" ? "active" : ""} onClick={() => setLayout("cose")}>
                    力导向
                  </button>
                  <button className={layout === "breadthfirst" ? "active" : ""} onClick={() => setLayout("breadthfirst")}>
                    分层
                  </button>
                  <button className={layout === "circle" ? "active" : ""} onClick={() => setLayout("circle")}>
                    环形
                  </button>
                </div>
              </div>
              <div className="tool-group">
                <input
                  className="input input-sm"
                  placeholder="搜索节点名称…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                <button className="btn btn-sm" onClick={() => setLayoutTick((x) => x + 1)}>
                  重新布局
                </button>
              </div>
            </div>

            <div className="graph-toolbar second">
              <div className="tool-group wrap">
                <span className="tool-label">关系</span>
                {allRelations.map((r) => (
                  <label key={r} className={`rel-check ${enabledRel.has(r) ? "on" : ""}`}>
                    <input
                      type="checkbox"
                      checked={enabledRel.has(r)}
                      onChange={() => {
                        setEnabledRel((prev) => {
                          const next = new Set(prev);
                          if (next.has(r)) next.delete(r);
                          else next.add(r);
                          return next;
                        });
                      }}
                    />
                    <span className="rel-dot" style={{ background: REL_COLORS[r] || "#94a3b8" }} />
                    {RELATION_ZH[r] || r}
                  </label>
                ))}
                <label className="rel-check on">
                  <input type="checkbox" checked={showEdgeLabels} onChange={(e) => setShowEdgeLabels(e.target.checked)} />
                  显示关系标签
                </label>
              </div>
            </div>

            <div className="graph-canvas-wrap">
              <div ref={containerRef} className="graph-canvas" />
              {visible.nodes.length === 0 && <div className="graph-empty">当前筛选条件下没有可显示的节点或关系，请调整筛选。</div>}
              <div className="graph-legend">
                {colorMode === "mastery" ? (
                  <>
                    <span className="legend-title">掌握度</span>
                    <span className="legend-item"><i style={{ background: "#dc2626" }} />未掌握</span>
                    <span className="legend-item"><i style={{ background: "#ea580c" }} />薄弱</span>
                    <span className="legend-item"><i style={{ background: "#d97706" }} />发展中</span>
                    <span className="legend-item"><i style={{ background: "#65a30d" }} />掌握</span>
                    <span className="legend-item"><i style={{ background: "#15803d" }} />熟练</span>
                    <span className="legend-item"><i style={{ background: "#cbd5e1" }} />未评估</span>
                    <span className="legend-item"><i className="dashed" />存在冲突</span>
                  </>
                ) : (
                  <>
                    <span className="legend-title">实体类型</span>
                    {Object.entries(NODE_TYPE_ZH)
                      .filter(([k]) => data.legend.node_types.includes(k))
                      .map(([k, zh]) => (
                        <span key={k} className="legend-item">
                          <i style={{ background: NODE_TYPE_COLOR[k] || "#64748b" }} />
                          {zh}
                        </span>
                      ))}
                  </>
                )}
              </div>
            </div>
            <div className="graph-foot">
              当前显示 {visible.nodes.length} 个节点、{visible.edges.length} 条关系（全图 {data.nodes.length} 节点 / {data.edges.length} 边）
              {colorMode === "mastery" && "；非单元实体不携带学习状态，以灰色显示"}
            </div>
          </div>

          <aside className="graph-side">
            {!selected ? (
              <Card title="节点详情">
                <div className="empty">
                  点击图中任意节点查看详情。
                  <br />
                  <br />
                  <span className="tiny">
                    「仅知识单元」模式展示拓扑结构（先修 / 相关关系）；「全部实体」模式可看到概念、公式、示例、误区等细粒度实体及其与单元的归属关系。红色虚线边框表示该单元存在矛盾证据或待验证状态。
                  </span>
                </div>
              </Card>
            ) : (
              <>
                <Card
                  title={
                    <span className="side-title">
                      {selected.name}
                      <Pill tone={selected.is_learning_unit ? "indigo" : "slate"}>
                        {NODE_TYPE_ZH[selected.node_type] || selected.node_type}
                        {selected.is_learning_unit ? " · 知识单元" : " · 细粒度实体"}
                      </Pill>
                    </span>
                  }
                >
                  {selected.aliases?.length > 0 && (
                    <div className="kv">
                      <div className="kv-label">别名 / 跨教材表述</div>
                      <div className="chips">
                        {selected.aliases.map((a: string) => (
                          <span key={a} className="chip">
                            {a}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                  <div className="kv">
                    <div className="kv-label">描述</div>
                    <div className="desc-text">{selected.description || "（无描述）"}</div>
                  </div>
                  {selected.is_learning_unit && (
                    <div className="kv">
                      <div className="kv-label">
                        学习者掌握度 <span className="muted">（{masteryLabel(selected.mastery_avg)}）</span>
                      </div>
                      {selected.conflict && <Notice kind="warn">该单元存在矛盾证据或迁移待验证，调度器会优先安排诊断。</Notice>}
                      {Object.keys(selected.mastery_by_dim || {}).length > 0 ? (
                        <div className="dim-list">
                          {Object.entries(selected.mastery_by_dim).map(([dim, st]: any) => (
                            <MasteryBar key={dim} label={DIM_ZH[dim] || dim} value={st.mastery} />
                          ))}
                        </div>
                      ) : (
                        <div className="muted small">还没有学习证据，暂无掌握度。</div>
                      )}
                      {(() => {
                        const task = current?.tasks.find((t) => t.unit_id === (selected.unit_id ?? selected.id));
                        return task ? (
                          <button className="btn btn-primary btn-sm" style={{ marginTop: 10 }} onClick={() => navigate(`/classroom?task=${task.id}`)}>
                            在智能课堂中学习该单元 →
                          </button>
                        ) : null;
                      })()}
                    </div>
                  )}
                  {selected.meta?.merged_from?.length > 0 && (
                    <div className="kv">
                      <div className="kv-label">融合来源教材</div>
                      <div className="chips">
                        {selected.meta.merged_from.map((d: string) => (
                          <span key={d} className="chip chip-primary">
                            《{d}》
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                  {selectedEdges.length > 0 && (
                    <div className="kv">
                      <div className="kv-label">关联关系（{selectedEdges.length}）</div>
                      <div className="rel-list">
                        {selectedEdges.slice(0, 14).map((e: any) => (
                          <button
                            key={e.id}
                            className="rel-item"
                            onClick={() => {
                              setSelectedId(Number(e.otherId));
                              const node = cyRef.current?.getElementById(String(e.otherId));
                              if (node) {
                                cyRef.current.animate({ center: { eles: node }, zoom: Math.max(cyRef.current.zoom(), 1.1) }, { duration: 250 });
                              }
                            }}
                          >
                            <span className="rel-tag" style={{ background: REL_COLORS[e.relation_type] || "#94a3b8" }}>
                              {RELATION_ZH[e.relation_type] || e.relation_type}
                            </span>
                            <span className="muted tiny">{e.outgoing ? "指向" : "来自"}</span>
                            <span>{e.otherName}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </Card>

                {selected.meta?.expressions?.length > 0 && (
                  <Card title="多教材表述" subtitle={`保留 ${selected.meta.expressions.length} 份表述`}>
                    {selected.meta.expressions.map((ex: any, i: number) => (
                      <div key={i} className="expr-item">
                        <div className="expr-src">
                          《{ex.document_title}》{ex.page ? ` · 第 ${ex.page} 页` : ""}
                        </div>
                        <div className="expr-text">{ex.description || "（无描述）"}</div>
                      </div>
                    ))}
                  </Card>
                )}

                {selected.sources?.length > 0 && (
                  <Card title="来源与引文" subtitle={`${selected.sources.length} 处可追溯来源`}>
                    {selected.sources.slice(0, 8).map((s: any) => (
                      <div key={s.source_id} className="source-item">
                        <div className="expr-src">
                          《{s.document_title}》{s.page ? ` · 第 ${s.page} 页` : ""}
                          {s.quote ? ` · “${String(s.quote).slice(0, 60)}”` : ""}
                        </div>
                        {s.expression && <div className="expr-text tiny">{String(s.expression).slice(0, 300)}</div>}
                      </div>
                    ))}
                  </Card>
                )}
              </>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
