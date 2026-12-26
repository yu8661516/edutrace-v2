import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { errText, getJSON, postJSON } from "../api";
import { Card, Empty, ErrorBox, Loading, MasteryBar, Notice, Pill, Stat, Tabs } from "../components/ui";
import {
  ACTION,
  CLAIM_STATUS,
  DIM_ZH,
  EVENT_ZH,
  eventSummary as eventText,
  fmtDate,
  fmtPct,
  masteryLabel,
} from "../labels";
import { useApp } from "../store";

function claimTone(status: string): string {
  switch (status) {
    case "active":
      return "green";
    case "disputed":
      return "red";
    case "superseded":
      return "slate";
    case "retracted":
      return "amber";
    case "forgotten":
      return "slate";
    default:
      return "slate";
  }
}

export default function MemoryPage() {
  const { currentId, current, refreshCurrent } = useApp();
  const navigate = useNavigate();

  const [data, setData] = useState<any | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [onlyConflict, setOnlyConflict] = useState(false);
  const [onlyStudied, setOnlyStudied] = useState(true);

  const [eventsData, setEventsData] = useState<any | null>(null);
  const [eventType, setEventType] = useState("");
  const [eventsLoading, setEventsLoading] = useState(false);
  const [sideTab, setSideTab] = useState("events");

  const [editKey, setEditKey] = useState<string | null>(null);
  const [editMastery, setEditMastery] = useState(0.5);
  const [editReason, setEditReason] = useState("教师人工修正");
  const [saving, setSaving] = useState(false);

  const loadMemory = useCallback(async () => {
    if (!currentId) return;
    setLoading(true);
    setError(null);
    try {
      const d = await getJSON(`/api/courses/${currentId}/memory`);
      setData(d);
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, [currentId]);

  const loadEvents = useCallback(
    async (limit = 80) => {
      if (!currentId) return;
      setEventsLoading(true);
      try {
        const qs = new URLSearchParams({ limit: String(limit), offset: "0" });
        if (eventType) qs.set("event_type", eventType);
        const d = await getJSON(`/api/courses/${currentId}/memory/events?${qs.toString()}`);
        setEventsData(d);
      } catch (e) {
        setError(errText(e));
      } finally {
        setEventsLoading(false);
      }
    },
    [currentId, eventType],
  );

  useEffect(() => {
    setData(null);
    setEventsData(null);
    setNotice(null);
    setEditKey(null);
    setEventType("");
  }, [currentId]);

  useEffect(() => {
    loadMemory();
  }, [loadMemory]);

  useEffect(() => {
    loadEvents(80);
  }, [loadEvents]);

  async function reloadAll() {
    await loadMemory();
    await loadEvents(80);
    refreshCurrent().catch(() => undefined);
  }

  function openEditor(unitId: number, dim: string, mastery: number) {
    const key = `${unitId}:${dim}`;
    if (editKey === key) {
      setEditKey(null);
      return;
    }
    setEditKey(key);
    setEditMastery(Number(mastery.toFixed(2)));
    setEditReason("教师人工修正");
    setNotice(null);
  }

  async function saveCorrect(unitId: number, dim: string) {
    if (!currentId || saving) return;
    setSaving(true);
    setError(null);
    try {
      const res = await postJSON(`/api/courses/${currentId}/memory/correct`, {
        unit_id: unitId,
        dimension: dim,
        mastery: Number(editMastery),
        reason: editReason || "人工修正",
      });
      setNotice(`已修正单元 #${unitId} 的「${DIM_ZH[dim] || dim}」掌握度为 ${Number(res.mastery).toFixed(2)}，生成声明 v${res.claim_version} 并写入事件 #${res.event_id}。`);
      setEditKey(null);
      await reloadAll();
    } catch (e) {
      setError(errText(e));
    } finally {
      setSaving(false);
    }
  }

  async function forget(unitId: number, dim: string | null) {
    if (!currentId || saving) return;
    const label = dim ? `「${DIM_ZH[dim] || dim}」维度` : "该单元全部掌握状态";
    if (!window.confirm(`确定要移除单元 #${unitId} 的${label}吗？\n系统会将其标记为已遗忘并保留事件审计记录。`)) return;
    setSaving(true);
    setError(null);
    try {
      const res = await postJSON(`/api/courses/${currentId}/memory/forget`, { unit_id: unitId, dimension: dim });
      const removedCount = Array.isArray(res.removed) ? res.removed.length : Number(res.removed || 0);
      setNotice(`已处理遗忘请求：移除 ${removedCount} 条状态，相关声明已标记为已遗忘，事件 #${res.event_id} 已记录。`);
      setEditKey(null);
      await reloadAll();
    } catch (e) {
      setError(errText(e));
    } finally {
      setSaving(false);
    }
  }

  if (!currentId) return <Empty text="请先选择课程" />;
  if (loading && !data) return <Loading text="正在加载长期记忆…" />;
  if (error && !data) return <ErrorBox error={error} />;
  if (!data) return <Empty text="暂无记忆数据" />;

  const sm = data.summary;
  const units: any[] = (data.units || []).filter((u: any) => {
    if (onlyConflict && !u.states.some((s: any) => s.conflict || s.needs_verification)) return false;
    return true;
  }).filter((u: any) => (onlyConflict || !onlyStudied ? true : u.states.length > 0));

  const taskForUnit = (unitId: number) => current?.tasks.find((t) => t.unit_id === unitId)?.id ?? null;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">STEP 06 · 记忆管理</div>
          <h1 className="page-title">长期记忆：状态、声明与证据</h1>
          <p className="page-lead">
            每条掌握度声明都带有版本、置信度与证据事件；矛盾证据不会直接推翻旧判断，而是新增一条「争议中」声明并触发诊断；后续证据若确认新状态则旧声明被替代，若判定误报则争议声明作废、恢复旧判断。
            遗忘曲线使掌握度随时间自然衰减，复习可延长半衰期。你也可以在这里人工修正或移除记忆。
          </p>
        </div>
        <div className="head-actions">
          <button className="btn" onClick={reloadAll} disabled={loading}>
            {loading ? "刷新中…" : "刷新记忆"}
          </button>
        </div>
      </div>

      <ErrorBox error={error} />
      {notice && <Notice kind="ok">{notice}</Notice>}

      <div className="stat-grid">
        <Stat label="已评估知识单元" value={sm.unit_count} hint="存在记忆状态或声明的单元" />
        <Stat label="掌握状态（单元×维度）" value={sm.state_count} hint="记忆 / 理解 / 应用 / 分析" />
        <Stat label="声明版本总数" value={sm.claim_count} hint="同一状态的历次判断" />
        <Stat label="待处理冲突" value={sm.conflict_count} hint="争议中或待验证" tone={sm.conflict_count ? "danger" : "ok"} />
        <Stat label="学习事件总数" value={sm.event_count} hint="记忆的唯一事实来源" />
        <Stat label="当前课程" value={`#${currentId}`} hint={(current?.title || "").slice(0, 18)} />
      </div>

      {(data.conflicts || []).length > 0 && (
        <Card title="⚠ 待处理冲突与待验证状态" subtitle="调度器会让这些单元优先进入诊断动作（DIAGNOSE）">
          <div className="conflict-grid">
            {data.conflicts.map((c: any, i: number) => (
              <div key={i} className="conflict-card">
                <div className="conflict-head">
                  <div>
                    <div className="strong">{c.unit_title}</div>
                    <div className="tiny muted">{c.dimension_zh} · 当前估计掌握度 {Math.round((c.mastery ?? 0) * 100)}%</div>
                  </div>
                  <Pill tone="red">{c.conflict ? "矛盾证据" : "迁移待验证"}</Pill>
                </div>
                {c.disputed_claim && (
                  <div className="claim-quote disputed">
                    <div className="tiny muted">争议声明（待验证）· v{c.disputed_claim.version}</div>
                    <div>{c.disputed_claim.claim_text}</div>
                    <div className="tiny muted">陈述时掌握度 {Number(c.disputed_claim.mastery).toFixed(2)} · 置信度 {Number(c.disputed_claim.confidence).toFixed(2)}</div>
                  </div>
                )}
                <div className="conflict-foot">
                  <span className="tiny muted">
                    {c.conflict
                      ? "下一次高可信证据如与旧声明相反 → 确认新状态；与旧声明一致 → 判定误报。"
                      : "由其他课程迁移而来，需通过诊断题验证后再沿用。"}
                  </span>
                  <button className="btn btn-sm btn-primary" onClick={() => navigate(`/classroom?task=${taskForUnit(c.unit_id)}`)} disabled={!taskForUnit(c.unit_id)}>
                    去诊断 →
                  </button>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      <div className="memory-layout">
        <div className="memory-main">
          <Card
            title="记忆状态与声明版本"
            subtitle="掌握度已按当前时间做遗忘衰减；声明保存的是更新时刻的值"
            right={
              <div className="inline-tools">
                <label className="check-inline">
                  <input type="checkbox" checked={onlyStudied} onChange={(e) => setOnlyStudied(e.target.checked)} />
                  隐藏未学习单元
                </label>
                <label className="check-inline">
                  <input type="checkbox" checked={onlyConflict} onChange={(e) => setOnlyConflict(e.target.checked)} />
                  仅看冲突 / 待验证
                </label>
              </div>
            }
          >
            {units.length === 0 && <Empty text={onlyConflict ? "没有冲突或待验证的单元" : "该课程还没有学习记忆，去智能课堂作答试试"} />}

            {units.map((u: any) => (
              <div key={u.unit_id} className="memory-unit">
                <div className="memory-unit-head">
                  <div>
                    <div className="memory-unit-title">{u.unit_title}</div>
                    <div className="tiny muted">{u.description || "（无描述）"}</div>
                  </div>
                  <div className="unit-badges">
                    <Pill tone="slate">{u.states.length} 个状态</Pill>
                    <Pill tone="slate">{u.claims.length} 个声明版本</Pill>
                  </div>
                </div>

                {u.states.map((st: any) => {
                  const key = `${u.unit_id}:${st.dimension}`;
                  const editing = editKey === key;
                  return (
                    <div key={st.dimension} className={`state-row ${st.conflict || st.needs_verification ? "conflict" : ""}`}>
                      <div className="state-main">
                        <div className="state-head">
                          <Pill tone="indigo">{st.dimension_zh || DIM_ZH[st.dimension] || st.dimension}</Pill>
                          <span className="strong" style={{ color: st.conflict ? "#dc2626" : undefined }}>
                            {masteryLabel(st.mastery)}
                          </span>
                          {st.conflict && <Pill tone="red">矛盾证据</Pill>}
                          {st.needs_verification && <Pill tone="amber">待验证</Pill>}
                          {st.active_claim && <Pill tone="green">生效声明 v{st.active_claim.version}</Pill>}
                          {st.disputed_claim && <Pill tone="red">争议声明 v{st.disputed_claim.version}</Pill>}
                        </div>
                        <MasteryBar value={st.mastery} />
                        <div className="state-meta">
                          <span>衰减后掌握度 {Number(st.mastery).toFixed(2)}</span>
                          <span>更新时 {Number(st.mastery_at_update).toFixed(2)}</span>
                          <span>置信度 {Math.round((st.confidence ?? 0) * 100)}%</span>
                          <span>证据 {st.evidence_count} 条</span>
                          <span>复习 {st.review_count ?? 0} 次</span>
                          <span>距上次 {Number(st.days_since_update ?? 0).toFixed(1)} 天</span>
                          <span>半衰期 {Number(st.half_life_days ?? 0).toFixed(1)} 天</span>
                          <span className={st.forgetting_risk >= 0.35 ? "danger-text" : ""}>遗忘风险 {fmtPct(st.forgetting_risk)}</span>
                        </div>
                        {(st.disputed_claim || st.active_claim) && (
                          <div className="claim-line">
                            {st.disputed_claim && (
                              <div className="claim-quote disputed">
                                <span className="tiny muted">争议中：</span>
                                {st.disputed_claim.claim_text}
                              </div>
                            )}
                            {st.active_claim && (
                              <div className="claim-quote">
                                <span className="tiny muted">生效：</span>
                                {st.active_claim.claim_text}
                              </div>
                            )}
                          </div>
                        )}
                        {editing && (
                          <div className="editor">
                            <div className="editor-row">
                              <span className="tiny muted">修正为</span>
                              <input
                                type="range"
                                min={0}
                                max={1}
                                step={0.01}
                                value={editMastery}
                                onChange={(e) => setEditMastery(Number(e.target.value))}
                              />
                              <input
                                className="input input-sm"
                                type="number"
                                min={0}
                                max={1}
                                step={0.01}
                                value={editMastery}
                                onChange={(e) => setEditMastery(Math.max(0, Math.min(1, Number(e.target.value))))}
                                style={{ width: 84 }}
                              />
                              <span className="strong">{Math.round(editMastery * 100)}%</span>
                            </div>
                            <div className="editor-row">
                              <span className="tiny muted">修正理由</span>
                              <input
                                className="input input-sm"
                                value={editReason}
                                onChange={(e) => setEditReason(e.target.value)}
                                placeholder="例如：课堂口头提问确认已掌握"
                              />
                            </div>
                            <div className="editor-row">
                              <button className="btn btn-sm btn-primary" onClick={() => saveCorrect(u.unit_id, st.dimension)} disabled={saving}>
                                {saving ? "保存中…" : "保存人工修正（生成新版本声明）"}
                              </button>
                              <button className="btn btn-sm" onClick={() => setEditKey(null)} disabled={saving}>
                                取消
                              </button>
                              <button className="btn btn-sm btn-danger-ghost" onClick={() => forget(u.unit_id, st.dimension)} disabled={saving}>
                                遗忘该维度
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                      <div className="state-actions">
                        <button className="btn btn-sm" onClick={() => openEditor(u.unit_id, st.dimension, st.mastery_at_update ?? st.mastery)}>
                          {editing ? "收起" : "修正"}
                        </button>
                        <button className="btn btn-sm btn-ghost" onClick={() => forget(u.unit_id, st.dimension)} disabled={saving} title="移除该维度的记忆状态与声明">
                          遗忘
                        </button>
                      </div>
                    </div>
                  );
                })}

                {u.claims.length > 0 && (
                  <details className="claim-history" open={u.states.some((s: any) => s.conflict || s.needs_verification)}>
                    <summary>声明版本历史（{u.claims.length}）</summary>
                    <div className="table-wrap">
                      <table className="table table-sm">
                        <thead>
                          <tr>
                            <th>版本</th>
                            <th>维度</th>
                            <th>状态</th>
                            <th>声明内容</th>
                            <th>掌握度</th>
                            <th>置信度</th>
                            <th>证据数</th>
                            <th>更新时间</th>
                          </tr>
                        </thead>
                        <tbody>
                          {u.claims.map((c: any) => (
                            <tr key={c.id}>
                              <td>v{c.version}</td>
                              <td>{c.dimension_zh || DIM_ZH[c.dimension] || c.dimension}</td>
                              <td>
                                <Pill tone={claimTone(c.status)}>{CLAIM_STATUS[c.status] || c.status}</Pill>
                              </td>
                              <td className="claim-cell">{c.claim_text}</td>
                              <td>{Number(c.mastery).toFixed(2)}</td>
                              <td>{Number(c.confidence).toFixed(2)}</td>
                              <td>{(c.evidence_event_ids || []).length}</td>
                              <td className="tiny muted">{fmtDate(c.updated_at || c.created_at)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </details>
                )}
              </div>
            ))}
          </Card>
        </div>

        <aside className="memory-side">
          <Tabs
            tabs={[
              { key: "events", label: `学习事件（${eventsData?.total ?? sm.event_count}）` },
              { key: "interventions", label: `教学干预（${(data.interventions || []).length}）` },
            ]}
            active={sideTab}
            onChange={setSideTab}
          />
          {sideTab === "events" && (
            <Card
              title="事件日志"
              subtitle="只追加、不可变；记忆状态由事件重放推导"
              right={
                <select className="input input-sm" value={eventType} onChange={(e) => setEventType(e.target.value)}>
                  <option value="">全部类型</option>
                  {(eventsData?.event_types || []).map((t: any) => (
                    <option key={t.event_type} value={t.event_type}>
                      {EVENT_ZH[t.event_type] || t.event_type}（{t.count}）
                    </option>
                  ))}
                </select>
              }
            >
              {eventsLoading && !eventsData && <Loading text="加载事件…" />}
              {(eventsData?.events || []).length === 0 && <Empty text="没有匹配的事件" />}
              <div className="event-list">
                {(eventsData?.events || []).map((e: any) => (
                  <div key={e.id} className={`event-item ${e.event_type.startsWith("memory_conflict") ? "conflict" : ""}`}>
                    <div className="event-head">
                      <Pill
                        tone={
                          e.event_type === "memory_conflict"
                            ? "red"
                            : e.event_type === "memory_conflict_resolved" || e.event_type === "task_completed"
                              ? "green"
                              : e.event_type.startsWith("memory_")
                                ? "indigo"
                                : "slate"
                        }
                      >
                        {EVENT_ZH[e.event_type] || e.event_type}
                      </Pill>
                      <span className="tiny muted">#{e.id} · {fmtDate(e.created_at)}</span>
                    </div>
                    <div className="event-text">{eventText(e)}</div>
                  </div>
                ))}
              </div>
              {eventsData && eventsData.events.length < eventsData.total && (
                <button className="btn btn-sm btn-block" onClick={() => loadEvents(eventsData.events.length + 80)} disabled={eventsLoading}>
                  {eventsLoading ? "加载中…" : `加载更多（已显示 ${eventsData.events.length} / ${eventsData.total}）`}
                </button>
              )}
            </Card>
          )}
          {sideTab === "interventions" && (
            <Card title="教学干预记录" subtitle="系统每次投放材料时的动作与理由">
              {(data.interventions || []).length === 0 && <Empty text="暂无干预记录" />}
              <div className="event-list">
                {(data.interventions || []).map((i: any) => (
                  <div key={i.id} className="event-item">
                    <div className="event-head">
                      <span className={`action-badge action-${i.action}`}>{i.action_zh || ACTION[i.action] || i.action}</span>
                      <span className="tiny muted">{fmtDate(i.created_at)}</span>
                    </div>
                    <div className="event-text">{i.rationale}</div>
                    {i.meta?.mode && <div className="tiny muted">生成模式：{i.meta.mode}</div>}
                  </div>
                ))}
              </div>
            </Card>
          )}
        </aside>
      </div>
    </div>
  );
}
