import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { errText, getJSON } from "../api";
import { Card, Empty, ErrorBox, Loading, MasteryBar, Notice, Pill, Stat } from "../components/ui";
import {
  ACTION,
  CATEGORY,
  DIM_ZH,
  EVENT_ZH,
  TASK_STATUS,
  eventSummary,
  fmtDate,
  fmtPct,
  masteryLabel,
} from "../labels";
import { useApp } from "../store";

export default function LearningPage() {
  const { currentId, current, refreshCurrent } = useApp();
  const navigate = useNavigate();
  const [data, setData] = useState<any | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!currentId) return;
    setLoading(true);
    setError(null);
    try {
      const d = await getJSON(`/api/courses/${currentId}/learning-center`);
      setData(d);
      refreshCurrent().catch(() => undefined);
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, [currentId, refreshCurrent]);

  useEffect(() => {
    setData(null);
    load();
  }, [load]);

  if (!currentId) return <Empty text="请先选择课程" />;
  if (loading && !data) return <Loading text="正在汇总学习进度…" />;
  if (error && !data) return <ErrorBox error={error} />;
  if (!data) return <Empty text="暂无学习数据" />;

  const p = data.progress;
  const nxt = data.next;
  const goTask = (taskId: number | null | undefined) => {
    if (taskId) navigate(`/classroom?task=${taskId}`);
  };
  const taskForUnit = (unitId: number) => current?.tasks.find((t) => t.unit_id === unitId)?.id ?? null;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">STEP 05 · 学习中心</div>
          <h1 className="page-title">{current?.title || "学习中心"}</h1>
          <p className="page-lead">
            汇总课程进度、当前推荐、长期薄弱点、到期复习项与待处理的记忆冲突。所有指标实时由学习事件与长期记忆计算得出。
          </p>
        </div>
        <div className="head-actions">
          <button className="btn" onClick={load} disabled={loading}>
            {loading ? "刷新中…" : "刷新数据"}
          </button>
        </div>
      </div>

      <ErrorBox error={error} />

      <div className="stat-grid">
        <Stat label="任务完成率" value={fmtPct(p.completion_rate)} hint={`${p.completed_tasks} / ${p.total_tasks} 个任务已完成`} tone="ok" />
        <Stat label="学习中的任务" value={p.in_progress_tasks} hint="已产生学习记录但尚未达标" />
        <Stat label="已投入 / 计划时长" value={`${p.studied_minutes} / ${p.planned_minutes} 分钟`} hint="按已完成任务估算" />
        <Stat label="薄弱单元" value={p.weak_count} hint="掌握度 <65% / 冲突 / 待验证" tone={p.weak_count ? "warn" : "ok"} />
        <Stat label="到期复习" value={p.due_review_count} hint="已掌握但遗忘风险较高" tone={p.due_review_count ? "warn" : "ok"} />
        <Stat label="待处理冲突" value={p.conflict_count} hint="矛盾证据或迁移待验证" tone={p.conflict_count ? "danger" : "ok"} />
      </div>

      {nxt && (
        <Card className="next-hero">
          {nxt.all_completed ? (
            <div className="next-hero-done">
              <div className="big-emoji">🎉</div>
              <div>
                <div className="next-hero-title">全部任务已完成</div>
                <div className="muted">
                  掌握得不错！建议定期回到学习中心查看「到期复习」，或到记忆管理回顾你的掌握度声明与冲突解决记录。
                </div>
              </div>
              <button className="btn" onClick={() => navigate("/memory")}>
                查看记忆管理
              </button>
            </div>
          ) : (
            <div className="next-hero-inner">
              <div className="next-hero-left">
                <div className="tiny muted">教学引擎推荐下一步</div>
                <div className="next-hero-title">
                  <span className={`action-badge big action-${nxt.action}`}>{nxt.action_zh || ACTION[nxt.action] || nxt.action}</span>
                  {nxt.is_review && <Pill tone="amber">间隔复习</Pill>}
                  {nxt.task ? nxt.task.title : "重新规划课程"}
                </div>
                <div className="next-hero-rationale">{nxt.rationale}</div>
                {nxt.state && (
                  <div className="next-hero-state">
                    <MasteryBar
                      label={`${nxt.state.dimension_zh || DIM_ZH[nxt.state.dimension] || "掌握度"} · ${masteryLabel(nxt.state.mastery)}`}
                      value={nxt.state.mastery}
                    />
                    {nxt.priority && <span className="tiny muted">优先级 {Number(nxt.priority.score).toFixed(3)}</span>}
                  </div>
                )}
              </div>
              <div className="next-hero-right">
                <button className="btn btn-primary btn-lg" onClick={() => goTask(nxt.task_id)} disabled={!nxt.task_id}>
                  {nxt.is_review ? "去复习 →" : nxt.action === "DIAGNOSE" ? "去诊断 →" : "进入课堂 →"}
                </button>
              </div>
            </div>
          )}
        </Card>
      )}

      <div className="grid-3">
        <Card title="长期薄弱点" subtitle="按平均掌握度与遗忘风险排序">
          {data.weak_points.length === 0 && <Empty text="暂无薄弱点，继续保持！" />}
          {data.weak_points.map((w: any) => (
            <div key={w.unit_id} className="panel-item">
              <div className="panel-item-head">
                <div>
                  <div className="strong">{w.unit_title}</div>
                  <div className="tiny muted">平均掌握度 {Math.round(w.average_mastery * 100)}%</div>
                </div>
                <Pill tone="amber">{w.reasons?.[0] || "需提升"}</Pill>
              </div>
              {w.dimensions.map((d: any) => (
                <MasteryBar key={d.dimension} label={d.dimension_zh || DIM_ZH[d.dimension]} value={d.mastery} thin />
              ))}
              <div className="panel-item-foot">
                <span className="tiny muted">{w.reasons.join("；")}</span>
                <button className="btn btn-sm" onClick={() => goTask(taskForUnit(w.unit_id))} disabled={!taskForUnit(w.unit_id)}>
                  去学习
                </button>
              </div>
            </div>
          ))}
        </Card>

        <Card title="到期复习" subtitle="掌握度 ≥50% 且按遗忘曲线估计风险较高">
          {data.due_reviews.length === 0 && <Empty text="暂无需要复习的内容" />}
          {data.due_reviews.map((r: any, i: number) => (
            <div key={i} className="panel-item">
              <div className="panel-item-head">
                <div>
                  <div className="strong">{r.unit_title}</div>
                  <div className="tiny muted">
                    {r.dimension_zh || DIM_ZH[r.dimension]} · 上次学习后 {Number(r.days_since_update ?? 0).toFixed(1)} 天 · 半衰期估计 {Number(r.half_life_days ?? 0).toFixed(1)} 天
                  </div>
                </div>
                <Pill tone="amber">遗忘风险 {fmtPct(r.forgetting_risk)}</Pill>
              </div>
              <MasteryBar label="当前估计掌握度" value={r.mastery} />
              <div className="panel-item-foot">
                <span className="tiny muted">衰退后的值仍高于掌握参考线，但已出现明显遗忘风险</span>
                <button className="btn btn-sm btn-primary" onClick={() => goTask(taskForUnit(r.unit_id))} disabled={!taskForUnit(r.unit_id)}>
                  去复习
                </button>
              </div>
            </div>
          ))}
        </Card>

        <Card title="待处理冲突" subtitle="矛盾证据 / 跨课程迁移待验证">
          {data.conflicts.length === 0 && <Empty text="没有冲突或待验证状态" />}
          {data.conflicts.map((c: any, i: number) => (
            <div key={i} className="panel-item conflict">
              <div className="panel-item-head">
                <div>
                  <div className="strong">{c.unit_title}</div>
                  <div className="tiny muted">
                    {c.dimension_zh || DIM_ZH[c.dimension]} · 当前掌握度 {Math.round((c.mastery ?? 0) * 100)}%
                  </div>
                </div>
                <Pill tone="red">{c.conflict ? "矛盾证据" : "待验证"}</Pill>
              </div>
              <div className="tiny muted">
                {c.conflict
                  ? "最近的高可信证据与既有掌握状态方向相反，系统已保留旧声明并新增争议声明，等待进一步诊断题确认。"
                  : "该状态由其他课程迁移而来，但认知深度要求不同，需要先通过诊断。"}
              </div>
              <div className="panel-item-foot">
                <span />
                <button className="btn btn-sm btn-primary" onClick={() => goTask(taskForUnit(c.unit_id))} disabled={!taskForUnit(c.unit_id)}>
                  去诊断
                </button>
              </div>
            </div>
          ))}
        </Card>
      </div>

      <Card title="学习任务总览" subtitle="点击任意任务进入智能课堂；状态由作答结果自动驱动">
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th style={{ width: 44 }}>#</th>
                <th>任务</th>
                <th>层级 / 分类</th>
                <th>时长</th>
                <th>状态</th>
                <th>各维度掌握度</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {data.tasks.map((t: any) => {
                const dims = t.unit_state || {};
                return (
                  <tr key={t.id}>
                    <td className="muted">{t.order_index + 1}</td>
                    <td>
                      <div className="strong">{t.title}</div>
                      <div className="tiny muted">{CATEGORY[t.category] || t.category}</div>
                    </td>
                    <td>{t.level_zh}</td>
                    <td>{t.estimated_minutes}′</td>
                    <td>
                      <span className={`badge task-${t.status}`}>{TASK_STATUS[t.status] || t.status}</span>
                    </td>
                    <td style={{ minWidth: 220 }}>
                      {Object.keys(dims).length === 0 ? (
                        <span className="tiny muted">尚无证据</span>
                      ) : (
                        Object.entries(dims).map(([dim, st]: any) => (
                          <MasteryBar key={dim} label={DIM_ZH[dim] || dim} value={st.mastery} thin />
                        ))
                      )}
                    </td>
                    <td>
                      <button className="btn btn-sm btn-primary" onClick={() => goTask(t.id)}>
                        进入课堂
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid-2">
        <Card title="最近教学干预" subtitle="每次材料生成/诊断/补救都会记录理由">
          {data.recent_interventions.length === 0 && <Empty text="暂无干预记录" />}
          <div className="timeline">
            {data.recent_interventions.map((i: any) => (
              <div key={i.id} className="timeline-item">
                <span className={`action-badge action-${i.action}`}>{i.action_zh || ACTION[i.action] || i.action}</span>
                <div className="timeline-body">
                  <div>{i.rationale}</div>
                  <div className="tiny muted">{fmtDate(i.created_at)}</div>
                </div>
              </div>
            ))}
          </div>
        </Card>
        <Card title="最近学习事件" subtitle="事件日志是长期记忆的唯一事实来源">
          {data.recent_events.length === 0 && <Empty text="暂无学习事件" />}
          <div className="timeline">
            {data.recent_events.slice(0, 12).map((e: any) => (
              <div key={e.id} className="timeline-item">
                <Pill tone={e.event_type.startsWith("memory_conflict") ? "red" : e.event_type === "task_completed" ? "green" : "slate"}>
                  {EVENT_ZH[e.event_type] || e.event_type}
                </Pill>
                <div className="timeline-body">
                  <div>{eventSummary(e)}</div>
                  <div className="tiny muted">{fmtDate(e.created_at)}</div>
                </div>
              </div>
            ))}
          </div>
          <div className="form-actions" style={{ marginTop: 10 }}>
            <button className="btn btn-sm" onClick={() => navigate("/memory")}>
              查看完整事件与记忆声明 →
            </button>
          </div>
        </Card>
      </div>
    </div>
  );
}
