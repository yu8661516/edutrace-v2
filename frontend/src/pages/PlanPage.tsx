import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { delJSON, errText, postJSON } from "../api";
import { Card, Empty, ErrorBox, Loading, MasteryBar, Notice, Pill, Stat } from "../components/ui";
import { CATEGORY, DEPTH_SHORT, DIM_ZH, TASK_STATUS, fmtDate, fmtPct } from "../labels";
import { useApp } from "../store";
import type { CourseDetail, TaskView } from "../types";

export default function PlanPage() {
  const navigate = useNavigate();
  const { current, currentId, loadingCurrent, refreshCurrent, applyDetail, refreshCourses } = useApp();
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [replanOpen, setReplanOpen] = useState(false);
  const [replanning, setReplanning] = useState(false);
  const [taskFilter, setTaskFilter] = useState<"all" | "not_started" | "in_progress" | "completed">("all");

  // 重编排表单
  const [goal, setGoal] = useState("");
  const [depth, setDepth] = useState("apply");
  const [budget, setBudget] = useState(320);
  const [focus, setFocus] = useState("");

  useEffect(() => {
    if (current) {
      setGoal(current.goal || "");
      setDepth(current.depth || "apply");
      setBudget(current.time_budget_minutes || 320);
      const ft = current.preferences?.focus_topics;
      setFocus(Array.isArray(ft) ? ft.join("，") : "");
    }
  }, [current?.id]);

  useEffect(() => {
    setError(null);
    setNotice(null);
  }, [currentId]);

  const report = current?.compile_report || {};
  const tasks = useMemo(() => {
    const list = current?.tasks || [];
    return taskFilter === "all" ? list : list.filter((t) => t.status === taskFilter);
  }, [current, taskFilter]);

  if (!current && loadingCurrent) return <Loading text="正在加载课程编排…" />;
  if (!current) return <Empty text="请选择或创建一门课程" />;

  const unitTitleById = new Map(current.units.map((u) => [u.id, u.title]));
  const categories = (report.included_units || []).reduce<Record<string, number>>((acc, u: any) => {
    acc[u.category] = (acc[u.category] || 0) + 1;
    return acc;
  }, {});

  async function runReplan(e: React.FormEvent) {
    e.preventDefault();
    if (!current || replanning) return;
    setReplanning(true);
    setError(null);
    setNotice(null);
    try {
      const focusTopics = focus.split(/[,，、;；]+/).map((s) => s.trim()).filter(Boolean);
      const detail = await postJSON<CourseDetail>(`/api/courses/${current.id}/replan`, {
        goal,
        depth,
        time_budget_minutes: Number(budget),
        focus_topics: focusTopics,
      });
      applyDetail(detail);
      await refreshCourses();
      const r = detail.replan_report || {};
      setNotice(
        `重新编排完成：纳入 ${r.included_units?.length ?? "—"} 个单元，计划 ${r.total_estimated_minutes ?? "—"} 分钟 / 预算 ${r.budget_minutes ?? budget} 分钟，目标覆盖 ${fmtPct(r.coverage_rate)}。`,
      );
      setReplanOpen(false);
    } catch (err) {
      setError(errText(err));
    } finally {
      setReplanning(false);
    }
  }

  async function handleDelete() {
    if (!current) return;
    if (!window.confirm(`确定删除课程「${current.title}」及其全部任务、记忆与事件吗？`)) return;
    try {
      await delJSON(`/api/courses/${current.id}`);
      await refreshCourses();
      await refreshCurrent();
      navigate("/create");
    } catch (err) {
      setError(errText(err));
    }
  }

  const totalMinutes = report.total_estimated_minutes ?? current.planned_minutes;
  const budgetMinutes = report.budget_minutes ?? current.time_budget_minutes;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">STEP 02 · 课程编排</div>
          <h1 className="page-title">{current.title}</h1>
          <p className="page-lead">
            {current.goal || "（未设置学习目标）"}
            <span className="sep">·</span>
            深度：{DEPTH_SHORT[current.depth] || current.depth}
            <span className="sep">·</span>
            预算：{current.time_budget_minutes} 分钟
            <span className="sep">·</span>
            创建于 {fmtDate(current.created_at)}
          </p>
        </div>
        <div className="head-actions">
          <button className="btn" onClick={() => refreshCurrent().catch(() => undefined)}>
            刷新
          </button>
          <button className="btn btn-primary" onClick={() => setReplanOpen((v) => !v)}>
            {replanOpen ? "收起重编排" : "调整目标并重编排"}
          </button>
          <button className="btn btn-danger-ghost" onClick={handleDelete}>
            删除课程
          </button>
        </div>
      </div>

      <ErrorBox error={error} />
      {notice && <Notice kind="ok">{notice}</Notice>}
      {current.error && <Notice kind="warn">构建异常：{current.error}</Notice>}

      {replanOpen && (
        <Card title="重新编排课程" subtitle="修改目标、深度、预算或聚焦知识点后，编译器会保留已完成/学习中的任务状态">
          <form className="form" onSubmit={runReplan}>
            <div className="field">
              <label>学习目标</label>
              <input className="input" value={goal} onChange={(e) => setGoal(e.target.value)} />
            </div>
            <div className="field-row three">
              <div className="field">
                <label>认知深度</label>
                <select className="input" value={depth} onChange={(e) => setDepth(e.target.value)}>
                  <option value="understand">理解（understand）</option>
                  <option value="apply">应用（apply）</option>
                  <option value="analyze">分析（analyze）</option>
                </select>
              </div>
              <div className="field">
                <label>时间预算（分钟）</label>
                <input
                  className="input"
                  type="number"
                  min={15}
                  value={budget}
                  onChange={(e) => setBudget(Number(e.target.value))}
                />
              </div>
              <div className="field">
                <label>聚焦知识点（逗号分隔）</label>
                <input className="input" value={focus} onChange={(e) => setFocus(e.target.value)} />
              </div>
            </div>
            <div className="form-actions">
              <button className="btn btn-primary" disabled={replanning}>
                {replanning ? "正在重新编排…" : "执行重编排"}
              </button>
            </div>
          </form>
        </Card>
      )}

      <div className="stat-grid">
        <Stat label="知识单元" value={current.unit_count} hint={`来自 ${current.document_count} 份资料`} />
        <Stat label="教学任务" value={current.task_count} hint={`已完成 ${current.completed_tasks} 个`} />
        <Stat
          label="计划时长 / 预算"
          value={`${totalMinutes} / ${budgetMinutes} 分钟`}
          hint={report.feasible === false ? "超出预算，已触发裁剪" : "预算内可行"}
          tone={report.feasible === false ? "warn" : "ok"}
        />
        <Stat label="目标覆盖率" value={fmtPct(report.coverage_rate)} hint={`先修覆盖 ${fmtPct(report.prerequisite_coverage)}`} />
        <Stat label="薄弱 / 冲突单元" value={current.weak_unit_count} hint="掌握度不足、遗忘风险或矛盾证据" tone={current.weak_unit_count ? "warn" : ""} />
        <Stat label="图谱规模" value={`${current.graph_stats?.nodes ?? "—"} 节点`} hint={`${current.graph_stats?.edges ?? "—"} 条关系 · 融合 ${current.graph_stats?.merged_nodes_total ?? 0} 次`} />
      </div>

      <div className="grid-2">
        <Card
          title="编译报告"
          subtitle={`深度 ${DEPTH_SHORT[report.depth] || current.depth} · ${report.task_count ?? current.task_count} 个任务 · 核心 ${report.core_minutes ?? "—"} / 前置 ${report.prerequisite_minutes ?? "—"} / 拓展 ${report.extension_minutes ?? "—"} 分钟`}
        >
          <div className="kv">
            <div className="kv-label">重点目标单元</div>
            <div className="chips">
              {(report.target_unit_titles || []).map((t: string) => (
                <span key={t} className="chip chip-primary">
                  {t}
                </span>
              ))}
              {(report.target_unit_titles || []).length === 0 && <span className="muted">未指定聚焦知识点，按全课程目标排序</span>}
            </div>
          </div>
          {(report.trimmed_target_unit_titles || []).length > 0 && (
            <div className="kv">
              <div className="kv-label">因预算不足被裁剪的目标单元</div>
              <div className="chips">
                {(report.trimmed_target_unit_titles || []).map((t: string) => (
                  <span key={t} className="chip chip-danger">
                    {t}
                  </span>
                ))}
              </div>
            </div>
          )}
          <div className="kv">
            <div className="kv-label">单元分类</div>
            <div className="chips">
              {Object.entries(categories).map(([k, v]) => (
                <span key={k} className={`chip cat-${k}`}>
                  {CATEGORY[k] || k} × {v}
                </span>
              ))}
              {Object.keys(categories).length === 0 && <span className="muted">—</span>}
            </div>
          </div>
          {(report.warnings || []).length > 0 ? (
            <div className="kv">
              <div className="kv-label">编译提示</div>
              <ul className="bullet small">
                {(report.warnings || []).map((w: string, i: number) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </div>
          ) : (
            <div className="kv">
              <div className="kv-label">编译提示</div>
              <div className="muted">无警告。{(report.cycles_broken || []).length > 0 && `已打破 ${report.cycles_broken.length} 条先修环。`}</div>
            </div>
          )}
          {(report.included_units || []).length > 0 && (
            <div className="kv">
              <div className="kv-label">学习顺序（拓扑序）</div>
              <div className="order-flow">
                {(report.included_units || []).map((u: any, i: number) => (
                  <span key={u.unit_id ?? i} className="order-step">
                    <span className={`order-dot cat-${u.category}`} />
                    {u.title}
                    <span className="order-min">{u.estimated_minutes}′</span>
                    {i < (report.included_units || []).length - 1 && <span className="order-arrow">→</span>}
                  </span>
                ))}
              </div>
            </div>
          )}
          {(report.excluded_units || []).length > 0 && (
            <details className="details">
              <summary>未纳入的单元（{(report.excluded_units || []).length}）</summary>
              <div className="chips">
                {(report.excluded_units || []).map((u: any, i: number) => (
                  <span key={i} className="chip chip-muted" title={u.reason}>
                    {u.title}（{u.reason}）
                  </span>
                ))}
              </div>
            </details>
          )}
        </Card>

        <Card title="课程资料与知识图谱" subtitle={`${current.documents.length} 份资料 · 抽取模式 ${current.extraction_mode || "heuristic"}`}>
          <div className="doc-list">
            {current.documents.map((d) => (
              <div key={d.id} className="doc-item">
                <div className="doc-icon">{String(d.doc_type || "txt").toUpperCase().slice(0, 4)}</div>
                <div className="doc-main">
                  <div className="doc-title">{d.title}</div>
                  <div className="doc-sub">
                    {d.filename} · {d.pages} 页 · {d.chars} 字符
                  </div>
                </div>
                <Pill tone="slate">{d.status}</Pill>
              </div>
            ))}
          </div>
          {Object.keys(current.graph_stats || {}).length > 0 && (
            <div className="chips" style={{ marginTop: 12 }}>
              {Object.entries(current.graph_stats).map(([k, v]) => (
                <span key={k} className="chip chip-muted">
                  {k}: {String(v)}
                </span>
              ))}
            </div>
          )}
          {(current.migration?.inherited?.length || current.migration?.diagnostic_required?.length || 0) > 0 && (
            <Notice kind="info">
              本课程从既有课程迁移了 {current.migration?.inherited?.length ?? 0} 条记忆状态，
              {(current.migration?.diagnostic_required?.length ?? 0) > 0 &&
                ` 另有 ${current.migration?.diagnostic_required?.length} 条因认知深度不同已标记为待验证。`}
            </Notice>
          )}
        </Card>
      </div>

      <Card
        title="教学任务"
        subtitle="每个单元按目标深度拆分为若干学习任务；进行中的任务优先于未开始任务调度"
        right={
          <div className="seg seg-sm">
            {(["all", "not_started", "in_progress", "completed"] as const).map((k) => (
              <button key={k} className={taskFilter === k ? "active" : ""} onClick={() => setTaskFilter(k)}>
                {k === "all" ? `全部 ${current.tasks.length}` : `${TASK_STATUS[k]} ${current.tasks.filter((t) => t.status === k).length}`}
              </button>
            ))}
          </div>
        }
      >
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th style={{ width: 44 }}>#</th>
                <th>任务</th>
                <th>所属单元</th>
                <th>层级</th>
                <th>分类</th>
                <th>时长</th>
                <th>目标相关</th>
                <th>状态</th>
                <th style={{ width: 170 }}>单元掌握度</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {tasks.map((t: TaskView) => {
                const unit = current.units.find((u) => u.id === t.unit_id);
                const dims = unit?.states || {};
                const avg = unit?.mastery_avg ?? null;
                return (
                  <tr key={t.id}>
                    <td className="muted">{t.order_index + 1}</td>
                    <td>
                      <div className="strong">{t.title}</div>
                      {t.prerequisites.length > 0 && (
                        <div className="tiny muted">先修：{t.prerequisites.map((p) => p.title).join("、")}</div>
                      )}
                    </td>
                    <td>{unit?.title || unitTitleById.get(t.unit_id) || "—"}</td>
                    <td>{t.level_zh}</td>
                    <td>
                      <span className={`chip cat-${t.category}`}>{CATEGORY[t.category] || t.category_zh}</span>
                    </td>
                    <td>{t.estimated_minutes}′</td>
                    <td>{fmtPct(t.relevance)}</td>
                    <td>
                      <span className={`badge task-${t.status}`}>{TASK_STATUS[t.status] || t.status}</span>
                    </td>
                    <td>
                      <MasteryBar value={avg} thin />
                      <div className="dim-dots">
                        {Object.entries(dims).map(([dim, st]: any) => (
                          <span key={dim} className="tiny" title={`${DIM_ZH[dim] || dim}: ${st.mastery}`}>
                            {(DIM_ZH[dim] || dim).slice(0, 1)} {Math.round((st.mastery || 0) * 100)}
                          </span>
                        ))}
                        {unit?.conflict && <span className="tiny danger-text">⚠ 冲突</span>}
                      </div>
                    </td>
                    <td>
                      <button className="btn btn-sm btn-primary" onClick={() => navigate(`/classroom?task=${t.id}`)}>
                        去学习
                      </button>
                    </td>
                  </tr>
                );
              })}
              {tasks.length === 0 && (
                <tr>
                  <td colSpan={10}>
                    <Empty text="该筛选条件下没有任务" />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title="知识单元" subtitle={`${current.units.length} 个单元 · 先修关系来自融合后的图谱`}>
        <div className="unit-grid">
          {current.units.map((u) => (
            <div key={u.id} className={`unit-tile ${u.conflict ? "conflict" : ""}`}>
              <div className="unit-tile-head">
                <div>
                  <div className="unit-title">{u.title}</div>
                  {u.aliases.length > 0 && <div className="tiny muted">别名：{u.aliases.join("、")}</div>}
                </div>
                <div className="unit-badges">
                  <Pill tone="slate">难度 {u.difficulty}</Pill>
                  <Pill tone="slate">{u.estimated_minutes}′</Pill>
                  <Pill tone="slate">{u.source_count} 处来源</Pill>
                </div>
              </div>
              <div className="unit-desc">{u.description || "（无描述）"}</div>
              <div className="unit-meta">
                <span>先修：{u.prerequisite_unit_ids.length ? u.prerequisite_unit_ids.map((id) => unitTitleById.get(id) || `#${id}`).join("、") : "无"}</span>
                {u.last_category && (
                  <span className={`chip cat-${u.last_category}`}>
                    {CATEGORY[u.last_category] || u.last_category}
                  </span>
                )}
              </div>
              {u.detail_names.length > 0 && (
                <div className="tiny muted">抽取要点：{u.detail_names.join(" · ")}</div>
              )}
              <div className="unit-dims">
                {Object.entries(u.states).map(([dim, st]: any) => (
                  <MasteryBar key={dim} label={DIM_ZH[dim] || dim} value={st.mastery} />
                ))}
                {Object.keys(u.states).length === 0 && <div className="tiny muted">尚无学习证据</div>}
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
