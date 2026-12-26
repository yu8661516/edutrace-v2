import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { errText, getJSON, postJSON } from "../api";
import { Card, Empty, ErrorBox, Loading, MasteryBar, Notice, Pill, Tabs } from "../components/ui";
import {
  ACTION,
  CATEGORY,
  CHANGE_KIND,
  DIM_ZH,
  QUESTION_TYPE_ZH,
  TASK_STATUS,
} from "../labels";
import { useApp } from "../store";
import type { Recommendation } from "../types";

const PRIORITY_FIELDS: { key: string; label: string; weight: number; neg?: boolean }[] = [
  { key: "goal_relevance", label: "目标相关 G", weight: 0.25 },
  { key: "weakness", label: "薄弱度 W", weight: 0.23 },
  { key: "uncertainty", label: "不确定度 U", weight: 0.15 },
  { key: "forgetting_risk", label: "遗忘风险 F", weight: 0.15 },
  { key: "downstream_impact", label: "后续影响 B", weight: 0.12 },
  { key: "time_cost", label: "时间成本 C", weight: 0.1, neg: true },
];

const EXPLAIN_MODE_LABELS: Record<string, string> = {
  simple: "通俗解释",
  example: "举个例子",
  prereq: "联系先修",
  contrast: "对比易混",
};

const EXPLAIN_MODE_HINTS: Record<string, string> = {
  simple: "把这段原文换成更通俗的话，解释关键术语",
  example: "用一个具体例子说明这段原文",
  prereq: "读懂这段需要哪些先修知识",
  contrast: "辨析最容易混淆的概念、前提与条件",
};

function escapeRegex(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** 原文视图：对知识图谱术语做高亮（优先匹配更长的词）。 */
function highlightTerms(text: string, terms: string[]) {
  const valid = (terms || []).filter((t) => t && t.length >= 2).slice(0, 40);
  if (!valid.length) return text;
  const pattern = new RegExp(`(${valid.map(escapeRegex).join("|")})`, "gi");
  const lookup = new Set(valid.map((t) => t.toLowerCase()));
  return String(text || "")
    .split(pattern)
    .map((part, i) =>
      lookup.has(part.toLowerCase()) ? (
        <mark key={i} className="orig-term">
          {part}
        </mark>
      ) : (
        part
      ),
    );
}

function cleanBlockText(text: string): string {
  return String(text || "")
    .replace(/\*\*/g, "")
    .trim();
}

function splitParagraphs(text: string): string[] {
  return cleanBlockText(text)
    .split(/\n\s*\n/)
    .map((s) => s.trim())
    .filter(Boolean);
}

/** 教材原文（主视图）：按来源展示完整段落，段落可单独请求精讲，支持选中文字。 */
function OriginalReading({
  source,
  terms,
  selectionText,
  onSelectText,
  onExplainParagraph,
  explainDisabled,
}: {
  source: any;
  terms: string[];
  selectionText: string;
  onSelectText: (text: string) => void;
  onExplainParagraph: (index: number) => void;
  explainDisabled: boolean;
}) {
  const handleMouseUp = () => {
    const sel = window.getSelection();
    const raw = sel ? sel.toString() : "";
    const text = raw.replace(/\s+/g, " ").trim();
    if (text.length >= 6) onSelectText(text.slice(0, 1200));
  };
  const paragraphs: string[] = source?.paragraphs || [];
  return (
    <div className="original-wrap">
      <div className="original-head">
        <div>
          <div className="mat-kicker">教材原文 · 先自己读</div>
          <div className="original-doc">
            {source.document_title}
            {source.section ? ` · ${source.section}` : ""}
          </div>
          <div className="original-meta">
            {source.chapter && source.chapter !== source.section && <span>所属：{source.chapter}</span>}
            {source.page && (
              <span>
                第 {source.page}
                {source.page_end && source.page_end !== source.page ? `–${source.page_end}` : ""} 页
              </span>
            )}
            <span>共 {paragraphs.length} 段</span>
            {source.fallback && <span className="orig-warning">仅保留抽取引文（未找到完整原文块）</span>}
          </div>
        </div>
        {selectionText && <div className="orig-selection-flag">已选中 {selectionText.length} 字</div>}
      </div>
      <div className="original-body" onMouseUp={handleMouseUp}>
        {paragraphs.map((p, i) => (
          <div className="orig-para-row" key={i}>
            <span className="orig-para-no">{i + 1}</span>
            <p className="orig-para">{highlightTerms(p, terms)}</p>
            <button
              type="button"
              className="orig-para-btn"
              disabled={explainDisabled}
              onClick={() => onExplainParagraph(i)}
              title="只看不懂这一段？让 AI 结合原文讲清楚"
            >
              精讲这段
            </button>
          </div>
        ))}
      </div>
      <div className="orig-hint">读原文时如果卡住：可直接点某段右侧「精讲这段」，或用鼠标选中任意片段（≥6 字）后点下方「解释选中片段」。</div>
    </div>
  );
}

/** 按需精讲结果面板：明确区分 LLM 生成 / 离线导读，并标注原文出处与提示。 */
function ExplainPanel({
  explain,
  loading,
  error,
  activeMode,
}: {
  explain: any | null;
  loading: boolean;
  error: string | null;
  activeMode: string;
}) {
  if (loading) {
    return (
      <div className="explain-panel explain-panel-loading">
        <span className="explain-spark">✦</span> 正在基于教材原文与知识图谱生成「{EXPLAIN_MODE_LABELS[activeMode] || activeMode}」…
      </div>
    );
  }
  if (error) {
    return (
      <div className="explain-panel explain-panel-error">
        <ErrorBox error={error} />
      </div>
    );
  }
  if (!explain) return null;
  const isLLM = explain.explained_by === "llm";
  return (
    <div className={`explain-panel ${isLLM ? "is-llm" : "is-offline"}`}>
      <div className="explain-panel-head">
        <div>
          <div className="explain-kicker">按需精讲 · {explain.mode_zh || EXPLAIN_MODE_LABELS[explain.mode] || explain.mode}</div>
          <div className="explain-target">
            {explain.target?.label || "原文"}
            {explain.target?.document_title ? ` · ${explain.target.document_title}` : ""}
            {explain.target?.paragraph_index !== null && explain.target?.paragraph_index !== undefined
              ? `（第 ${explain.target.paragraph_index + 1} 段）`
              : ""}
          </div>
        </div>
        <div className="explain-badges">
          <span className={`explain-badge ${isLLM ? "badge-llm" : "badge-offline"}`}>
            {isLLM ? "LLM 生成" : "离线导读（未启用大模型）"}
          </span>
          {explain.cached && <span className="explain-badge badge-cache">缓存复用</span>}
        </div>
      </div>
      <div className="explain-body">
        {splitParagraphs(explain.explanation).map((p, i) => (
          <p key={i}>{p}</p>
        ))}
      </div>
      {explain.takeaway && (
        <div className="explain-takeaway">
          <span>一句话记住</span>
          {explain.takeaway}
        </div>
      )}
      <div className="explain-foot">
        {(explain.citations || []).map((c: any, i: number) => (
          <span key={i} className="explain-cite">
            参考原文：{c.document_title}
            {c.page ? ` 第 ${c.page} 页` : ""}
          </span>
        ))}
        {explain.note && <span className="explain-note">{explain.note}</span>}
      </div>
    </div>
  );
}

/** 次级 Tab：知识图谱整理的要点、示例、误区与自检（离线，不调用 LLM）。 */
function SupplementsView({
  supplements,
  onBack,
  onStartPractice,
}: {
  supplements: any;
  onBack: () => void;
  onStartPractice: () => void;
}) {
  const sup = supplements || {};
  const items: any[] = sup.key_point_items || [];
  const misconceptions: any[] = sup.misconceptions || [];
  return (
    <div className="supplements">
      <div className="supp-head">
        <div>
          <div className="supp-title">知识要点、示例与自测</div>
          <div className="supp-desc">以下内容由知识图谱离线整理（不调用大模型），适合读完原文后用来核对重点、检查理解。</div>
        </div>
        <button type="button" className="btn btn-sm" onClick={onBack}>
          ← 回到教材原文
        </button>
      </div>

      {items.length > 0 && (
        <div className="supp-block mat-kind-points">
          <div className="supp-block-title">关键要点</div>
          <div className="mat-items">
            {items.map((it: any, i: number) => (
              <div className="mat-item" key={i}>
                <div className="mat-item-no">{i + 1}</div>
                <div className="mat-item-body">
                  <div className="mat-item-title">{it.title}</div>
                  <div className="mat-item-text">{it.text}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {sup.example && (
        <div className="supp-block mat-kind-example">
          <div className="supp-block-title">示例与应用</div>
          {splitParagraphs(String(sup.example)).map((p, i) => (
            <p className="mat-p" key={i}>
              {p}
            </p>
          ))}
        </div>
      )}

      {misconceptions.length > 0 && (
        <div className="supp-block mat-kind-warning">
          <div className="supp-block-title">常见误区</div>
          <div className="mat-items">
            {misconceptions.map((it: any, i: number) => (
              <div className="mat-item" key={i}>
                <div className="mat-item-no">{i + 1}</div>
                <div className="mat-item-body">
                  <div className="mat-item-title">{it.title || "常见误区"}</div>
                  <div className="mat-item-text">{it.text}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {sup.check_question && (
        <div className="supp-block mat-kind-check">
          <div className="supp-block-title">自我检查</div>
          {splitParagraphs(String(sup.check_question)).map((p, i) => (
            <p className="mat-p" key={i}>
              {p}
            </p>
          ))}
        </div>
      )}

      <div className="material-actions">
        <button type="button" className="btn btn-primary" onClick={onStartPractice}>
          读完了？开始练习与作答 →
        </button>
      </div>
    </div>
  );
}

export default function ClassroomPage() {
  const { current, currentId, refreshCurrent, applyDetail } = useApp();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const queryTask = searchParams.get("task");

  const [taskId, setTaskId] = useState<number | null>(null);
  const [rec, setRec] = useState<Recommendation | null>(null);
  const [weakPoints, setWeakPoints] = useState<any[]>([]);
  const [recError, setRecError] = useState<string | null>(null);
  const [recLoading, setRecLoading] = useState(false);

  const [tab, setTab] = useState("material");
  const [reading, setReading] = useState<any | null>(null);
  const [readingLoading, setReadingLoading] = useState(false);
  const [readingError, setReadingError] = useState<string | null>(null);
  const [readingTick, setReadingTick] = useState(0);
  const [sourceIdx, setSourceIdx] = useState(0);
  const [matSubTab, setMatSubTab] = useState<"reading" | "notes">("reading");
  const [selectionText, setSelectionText] = useState("");
  const [explainMode, setExplainMode] = useState("simple");
  const [explain, setExplain] = useState<any | null>(null);
  const [explainTarget, setExplainTarget] = useState<any | null>(null);
  const [explainLoading, setExplainLoading] = useState(false);
  const [explainError, setExplainError] = useState<string | null>(null);

  const [diagnosis, setDiagnosis] = useState<any | null>(null);
  const [diagnosisLoading, setDiagnosisLoading] = useState(false);

  const [question, setQuestion] = useState<any | null>(null);
  const [questionLoading, setQuestionLoading] = useState(false);
  const [questionError, setQuestionError] = useState<string | null>(null);
  const [answer, setAnswer] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<any | null>(null);
  const [answerError, setAnswerError] = useState<string | null>(null);

  const [qaInput, setQaInput] = useState("");
  const [qaLoading, setQaLoading] = useState(false);
  const [qaError, setQaError] = useState<string | null>(null);
  const [qaHistory, setQaHistory] = useState<any[]>([]);

  const loadNext = useCallback(
    async (preferTask?: number | null) => {
      if (!currentId) return;
      setRecLoading(true);
      setRecError(null);
      try {
        const data = await getJSON<{ recommendation: Recommendation; weak_points: any[] }>(`/api/courses/${currentId}/next`);
        setRec(data.recommendation);
        setWeakPoints(data.weak_points || []);
        setTaskId((prev) => {
          if (preferTask) return preferTask;
          if (prev) return prev;
          return data.recommendation?.task_id ?? null;
        });
      } catch (e) {
        setRecError(errText(e));
      } finally {
        setRecLoading(false);
      }
    },
    [currentId],
  );

  // 切换课程：重置并加载推荐
  useEffect(() => {
    setTaskId(null);
    setRec(null);
    setReading(null);
    setQuestion(null);
    setResult(null);
    setQaHistory([]);
    setAnswer("");
    setSourceIdx(0);
    setMatSubTab("reading");
    setSelectionText("");
    setExplain(null);
    setExplainTarget(null);
    setExplainError(null);
    setTab("material");
    if (!currentId) return;
    const q = queryTask ? Number(queryTask) : NaN;
    loadNext(Number.isFinite(q) && q > 0 ? q : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentId]);

  // URL ?task= 变化（例如从其他页面跳转）
  useEffect(() => {
    const q = queryTask ? Number(queryTask) : NaN;
    if (!Number.isFinite(q) || q <= 0) return;
    setTaskId((prev) => (prev === q ? prev : q));
  }, [queryTask]);

  const selectTask = useCallback(
    (id: number) => {
      setTaskId(id);
      setSearchParams({ task: String(id) }, { replace: true });
      setQuestion(null);
      setQuestionError(null);
      setResult(null);
      setAnswer("");
      setAnswerError(null);
      setTab("material");
      setMatSubTab("reading");
      setSelectionText("");
      setExplain(null);
      setExplainTarget(null);
      setExplainError(null);
    },
    [setSearchParams],
  );

  // V2.3 加载教材原文（默认视图）+ 离线辅助要点；不调用 LLM
  useEffect(() => {
    if (!currentId || !taskId) return;
    let cancelled = false;
    setReadingLoading(true);
    setReadingError(null);
    setSelectionText("");
    setExplain(null);
    setExplainTarget(null);
    setExplainError(null);
    setMatSubTab("reading");
    getJSON(`/api/courses/${currentId}/tasks/${taskId}/reading`)
      .then((r) => {
        if (!cancelled) {
          setReading(r);
          setSourceIdx(0);
        }
      })
      .catch((e) => {
        if (!cancelled) {
          setReading(null);
          setReadingError(errText(e));
        }
      })
      .finally(() => {
        if (!cancelled) setReadingLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [currentId, taskId, readingTick]);

  // 按需精讲：整节原文 / 某一段 / 选中的原文片段（用户点击后才请求）
  const runExplain = useCallback(
    async (target: any, modeArg?: string) => {
      if (!currentId || !taskId) return;
      const mode = modeArg || explainMode;
      const source = reading?.sources?.[sourceIdx];
      setExplainMode(mode);
      setExplainTarget(target);
      setExplainLoading(true);
      setExplainError(null);
      setExplain(null);
      try {
        const body: any = { mode };
        if (source?.chunk_id !== undefined && source?.chunk_id !== null) body.source_chunk_id = source.chunk_id;
        if (target.kind === "paragraph") body.paragraph_index = target.paragraphIndex;
        if (target.kind === "selection") body.selection = target.selectionText || selectionText;
        const res = await postJSON(`/api/courses/${currentId}/tasks/${taskId}/explain`, body);
        setExplain(res);
        refreshCurrent().catch(() => undefined);
      } catch (e) {
        setExplainError(errText(e));
      } finally {
        setExplainLoading(false);
      }
    },
    [currentId, taskId, reading, sourceIdx, explainMode, selectionText, refreshCurrent],
  );

  // 加载多跳先修根因诊断（先修图谱 × 长期记忆）；作答完成后刷新
  useEffect(() => {
    if (!currentId || !taskId) return;
    let cancelled = false;
    setDiagnosisLoading(true);
    getJSON(`/api/courses/${currentId}/tasks/${taskId}/diagnosis`)
      .then((d) => {
        if (!cancelled) setDiagnosis(d);
      })
      .catch(() => {
        if (!cancelled) setDiagnosis(null);
      })
      .finally(() => {
        if (!cancelled) setDiagnosisLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [currentId, taskId, result, readingTick]);

  // 首次切到「练习与作答」时按需出题
  useEffect(() => {
    if (tab !== "practice" || !currentId || !taskId) return;
    if (question || questionLoading || result || submitting) return;
    let cancelled = false;
    setQuestionLoading(true);
    setQuestionError(null);
    postJSON(`/api/courses/${currentId}/tasks/${taskId}/question?purpose=practice`)
      .then((q) => {
        if (!cancelled) setQuestion(q);
      })
      .catch((e) => {
        if (!cancelled) setQuestionError(errText(e));
      })
      .finally(() => {
        if (!cancelled) setQuestionLoading(false);
      });
    return () => {
      cancelled = true;
    };
  // 注意：questionLoading 不能放进依赖（否则 setQuestionLoading(true) 会触发 cleanup 取消请求并卡在加载态）
  }, [tab, currentId, taskId, question, result, submitting, readingTick]);

  const task = useMemo(() => current?.tasks.find((t) => t.id === taskId) || null, [current, taskId]);
  const unit = useMemo(() => current?.units.find((u) => u.id === (task?.unit_id ?? reading?.task?.unit_id ?? reading?.unit?.id)) || null, [current, task, reading]);

  async function submitAnswer() {
    if (!currentId || !taskId || !question || !answer.trim() || submitting) return;
    setSubmitting(true);
    setAnswerError(null);
    try {
      const res = await postJSON(`/api/courses/${currentId}/tasks/${taskId}/answer`, {
        question_id: question.id,
        response: answer,
      });
      setResult(res);
      if (res.next) setRec(res.next);
      // 刷新课程详情以更新任务状态/掌握度
      const detail = await getJSON(`/api/courses/${currentId}`);
      applyDetail(detail);
      // 重新拉取推荐（后端返回的 next 已是最新，这里同步 weak_points）
      getJSON<{ weak_points: any[] }>(`/api/courses/${currentId}/next`)
        .then((d) => setWeakPoints(d.weak_points || []))
        .catch(() => undefined);
    } catch (e) {
      setAnswerError(errText(e));
    } finally {
      setSubmitting(false);
    }
  }

  function nextQuestion() {
    setResult(null);
    setQuestion(null);
    setAnswer("");
    setAnswerError(null);
    setQuestionError(null);
  }

  function followNext() {
    const n = result?.next || rec;
    if (!n) return;
    if (n.all_completed) {
      navigate("/learning");
      return;
    }
    if (n.task_id && n.task_id !== taskId) {
      selectTask(n.task_id);
    } else {
      // 同一任务：重新获取材料并出下一题
      setResult(null);
      setQuestion(null);
      setAnswer("");
      setReadingTick((x) => x + 1);
      setTab("material");
    }
  }

  async function askQuestion(e?: React.FormEvent) {
    e?.preventDefault();
    if (!currentId || !qaInput.trim() || qaLoading) return;
    setQaLoading(true);
    setQaError(null);
    const q = qaInput.trim();
    try {
      const res = await postJSON(`/api/courses/${currentId}/ask`, { question: q });
      setQaHistory((prev) => [{ question: q, result: res }, ...prev].slice(0, 8));
      setQaInput("");
    } catch (err) {
      setQaError(errText(err));
    } finally {
      setQaLoading(false);
    }
  }

  if (!currentId) return <Empty text="请先选择课程" />;
  if (!current) return <Loading text="正在加载课程…" />;

  const tabs = [
    { key: "material", label: "① 学习材料" },
    { key: "practice", label: `② 练习与作答${result ? " ✓" : ""}` },
    { key: "qa", label: "③ 课程问答" },
  ];

  const nextForDisplay = result?.next || rec;
  const done = current.tasks.filter((t) => t.status === "completed").length;
  const total = current.tasks.length;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">STEP 04 · 智能课堂</div>
          <h1 className="page-title">按需讲解 · 诊断练习 · 记忆更新</h1>
          <p className="page-lead">
            教学引擎依据当前学情与优先级选择下一个教学动作，按需生成材料与题目；每次作答都会进入长期记忆，影响掌握度、冲突判定与下一步推荐。
          </p>
        </div>
        <div className="head-actions">
          <div className="progress-mini">
            <div className="progress-mini-label">
              课程进度 <b>{done}/{total}</b>
            </div>
            <div className="mbar" style={{ width: 180 }}>
              <div className="mbar-fill" style={{ width: `${total ? (done / total) * 100 : 0}%`, background: "#4f46e5" }} />
            </div>
          </div>
        </div>
      </div>

      <ErrorBox error={recError} />

      <div className="classroom-layout">
        <div className="classroom-main">
          <Card className="task-banner">
            {task ? (
              <div className="task-banner-inner">
                <div>
                  <div className="tiny muted">当前任务</div>
                  <div className="task-banner-title">{task.title}</div>
                  <div className="task-banner-meta">
                    <span className={`chip cat-${task.category}`}>{CATEGORY[task.category] || task.category}</span>
                    <Pill tone="slate">{task.level_zh}</Pill>
                    <Pill tone="slate">{task.estimated_minutes} 分钟</Pill>
                    <span className={`badge task-${task.status}`}>{TASK_STATUS[task.status] || task.status}</span>
                    {task.mastery_stage_zh && task.mastery_stage !== "not_started" && (
                      <Pill tone={task.mastery_stage === "mastered" ? "green" : task.mastery_stage === "passed_low" ? "amber" : task.mastery_stage === "needs_diagnosis" ? "red" : "slate"}>
                        {task.mastery_stage === "passed_low" ? "已通过 · 待巩固" : task.mastery_stage_zh}
                      </Pill>
                    )}
                    {task.prerequisites.length > 0 && (
                      <span className="tiny muted">
                        先修：{task.prerequisites.map((p) => `${p.title}${p.completed ? " ✓" : ""}`).join("、")}
                      </span>
                    )}
                  </div>
                </div>
                <div className="task-banner-side">
                  {unit && unit.mastery_avg !== null && (
                    <div className="banner-mastery">
                      <div className="tiny muted">单元平均掌握度</div>
                      <MasteryBar value={unit.mastery_avg} />
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <Empty text="暂无可学习的任务" />
            )}
          </Card>

          <Tabs tabs={tabs} active={tab} onChange={setTab} />

          {tab === "material" && (
            <Card
              title={
                <span>
                  学习材料 <span className="material-priority-badge">先读原文 · 按需精讲</span>
                </span>
              }
              subtitle={
                reading
                  ? `当前任务：${reading.task?.title || task?.title || "学习任务"} · 掌握度约 ${Math.round((reading.state?.mastery ?? 0) * 100)}% · 原文来自 ${reading.meta?.source_count || 0} 个教材来源`
                  : undefined
              }
              right={
                <div className="inline-tools">
                  <button className="btn btn-sm" onClick={() => setReadingTick((x) => x + 1)} disabled={readingLoading}>
                    刷新原文
                  </button>
                </div>
              }
            >
              <ErrorBox error={readingError} />
              {readingLoading && !reading && <Loading text="正在加载教材原文与本节要点…" />}
              {reading && (() => {
                const sources: any[] = reading.sources || [];
                const safeIdx = sourceIdx < sources.length ? sourceIdx : 0;
                const source = sources[safeIdx] || null;
                const modeZh = EXPLAIN_MODE_LABELS[explainMode] || explainMode;
                return (
                  <div className="material-v3">
                    {reading.action_note && (
                      <div className="mat-guide">
                        <span className="mat-guide-tag">本节怎么学</span>
                        <span>{reading.action_note}</span>
                      </div>
                    )}
                    {Array.isArray(reading.supplements?.objectives) && reading.supplements.objectives.length > 0 && (
                      <div className="mat-objectives">
                        <div className="mat-objectives-title">学完本节，你将能够</div>
                        <ul>
                          {reading.supplements.objectives.slice(0, 4).map((o: string, i: number) => (
                            <li key={i}>{o}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {reading.rationale && (
                      <details className="mat-why">
                        <summary>为什么这样教？（推荐依据与学习状态）</summary>
                        <p>{reading.rationale}</p>
                      </details>
                    )}

                    <div className="mat-subtabs">
                      <button type="button" className={matSubTab === "reading" ? "active" : ""} onClick={() => setMatSubTab("reading")}>
                        ① 教材原文
                      </button>
                      <button type="button" className={matSubTab === "notes" ? "active" : ""} onClick={() => setMatSubTab("notes")}>
                        ② 要点 · 示例 · 误区 · 自测
                      </button>
                    </div>

                    {matSubTab === "reading" && (
                      source ? (
                        <>
                          {sources.length > 1 && (
                            <div className="orig-source-tabs">
                              <span className="orig-source-label">教材来源（{sources.length}）：</span>
                              {sources.map((s: any, i: number) => (
                                <button
                                  key={`${s.chunk_id ?? "c"}-${i}`}
                                  type="button"
                                  className={`orig-source-btn ${i === safeIdx ? "active" : ""}`}
                                  onClick={() => {
                                    setSourceIdx(i);
                                    setSelectionText("");
                                    setExplain(null);
                                    setExplainTarget(null);
                                    setExplainError(null);
                                  }}
                                >
                                  {s.document_title}
                                  {s.section ? ` · ${s.section}` : ""}
                                </button>
                              ))}
                            </div>
                          )}

                          <OriginalReading
                            source={source}
                            terms={reading.terms || []}
                            selectionText={selectionText}
                            explainDisabled={explainLoading}
                            onSelectText={(text) => {
                              setSelectionText(text);
                              setExplain(null);
                              setExplainTarget(null);
                              setExplainError(null);
                            }}
                            onExplainParagraph={(idx) => runExplain({ kind: "paragraph", paragraphIndex: idx })}
                          />

                          <div className="explain-bar">
                            <div className="explain-bar-main">
                              <div className="explain-bar-title">没看懂？让 AI 只基于原文与知识图谱帮你讲清楚</div>
                              <div className="explain-modes" role="group" aria-label="精讲模式">
                                {Object.entries(EXPLAIN_MODE_LABELS).map(([key, label]) => (
                                  <button
                                    key={key}
                                    type="button"
                                    title={EXPLAIN_MODE_HINTS[key]}
                                    className={`explain-mode ${explainMode === key ? "active" : ""}`}
                                    onClick={() => {
                                      setExplainMode(key);
                                      if (explainTarget) runExplain(explainTarget, key);
                                    }}
                                  >
                                    {label}
                                  </button>
                                ))}
                              </div>
                            </div>
                            <div className="explain-bar-actions">
                              <button
                                type="button"
                                className="btn btn-sm btn-primary"
                                disabled={explainLoading}
                                onClick={() => runExplain({ kind: "whole" })}
                              >
                                AI 精讲本节原文
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm"
                                disabled={explainLoading || !selectionText}
                                onClick={() => runExplain({ kind: "selection", selectionText })}
                              >
                                解释选中片段{selectionText ? `（${selectionText.length} 字）` : ""}
                              </button>
                            </div>
                          </div>
                          {selectionText && (
                            <div className="selection-tip">
                              已选中：<i>{selectionText.slice(0, 90)}{selectionText.length > 90 ? "…" : ""}</i>
                              <button
                                type="button"
                                className="link-btn"
                                onClick={() => {
                                  setSelectionText("");
                                  setExplain(null);
                                  setExplainTarget(null);
                                }}
                              >
                                清除选中
                              </button>
                            </div>
                          )}
                          {!explain && !explainLoading && !explainError && (
                            <div className="explain-placeholder">
                              建议先自己把原文读一遍；确实卡住时再点「AI 精讲本节原文」「精讲这段」或选中文字后「解释选中片段」——当前模式：<b>{modeZh}</b>（{EXPLAIN_MODE_HINTS[explainMode]}）。
                            </div>
                          )}
                          <ExplainPanel explain={explain} loading={explainLoading} error={explainError} activeMode={explainMode} />
                          <div className="reading-next">
                            <button type="button" className="btn btn-primary" onClick={() => setTab("practice")}>
                              读完原文，开始练习与作答 →
                            </button>
                          </div>
                        </>
                      ) : (
                        <div className="orig-empty">
                          <p>本单元暂无可用的教材原文片段。请查看「要点 · 示例 · 误区 · 自测」，或回到课程编排页重新导入教材。</p>
                          <button type="button" className="btn btn-sm" onClick={() => setMatSubTab("notes")}>
                            查看要点与自测
                          </button>
                        </div>
                      )
                    )}

                    {matSubTab === "notes" && (
                      <SupplementsView
                        supplements={reading.supplements || {}}
                        onBack={() => setMatSubTab("reading")}
                        onStartPractice={() => setTab("practice")}
                      />
                    )}
                  </div>
                );
              })()}
              {!readingLoading && !reading && !readingError && <Empty text="暂无学习材料" />}
            </Card>
          )}

          {tab === "practice" && (
            <Card
              title="练习与作答"
              subtitle={
                question
                  ? `${QUESTION_TYPE_ZH[question.question_type] || question.question_type} · 难度 ${question.difficulty ?? "—"} · 维度 ${DIM_ZH[question.dimension] || question.dimension || "—"} · 面向层级 ${question.level || "—"}`
                  : result
                    ? "本题已提交，查看反馈或继续下一题"
                    : undefined
              }
              right={
                <button className="btn btn-sm" onClick={nextQuestion} disabled={questionLoading || submitting}>
                  换一题
                </button>
              }
            >
              <ErrorBox error={questionError || answerError} />
              {!result && questionLoading && <Loading text="正在根据单元目标与当前掌握度出题…" />}
              {!result && !questionLoading && question && (
                <div className="practice">
                  {question.quality && question.quality.passed === false && (
                    <Notice kind="warn">该题未完全通过质量门控{"（需人工复核）"}</Notice>
                  )}
                  <div className="question-prompt">{question.prompt}</div>
                  {Array.isArray(question.options) && question.options.length > 0 && (
                    <div className="options">
                      {question.options.map((o: any) => {
                        const key = typeof o === "object" ? String(o.key ?? "") : "";
                        const text = typeof o === "object" ? String(o.text ?? "") : String(o);
                        const chosen = answer === key || answer === text;
                        return (
                          <button
                            type="button"
                            key={key || text}
                            className={`option ${chosen ? "chosen" : ""}`}
                            onClick={() => setAnswer(key || text)}
                          >
                            <span className="option-key">{key || "•"}</span>
                            <span>{text}</span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                  <div className="field">
                    <label>你的作答</label>
                    <textarea
                      className="input"
                      rows={question.options?.length ? 2 : 5}
                      value={answer}
                      onChange={(e) => setAnswer(e.target.value)}
                      placeholder={
                        question.options?.length
                          ? "点击上方选项，或直接输入选项字母 / 答案内容"
                          : question.question_type === "numeric"
                            ? "请输入数值结果"
                            : "请用文字写出你的答案"
                      }
                    />
                  </div>
                  <div className="form-actions">
                    <button className="btn btn-primary btn-lg" onClick={submitAnswer} disabled={!answer.trim() || submitting}>
                      {submitting ? "正在评分并更新长期记忆…" : "提交作答"}
                    </button>
                  </div>
                  <div className="tiny muted">提交后系统会依据证据强度与评分置信度更新掌握度；低可信证据不会直接推翻既有状态。</div>
                </div>
              )}
              {!result && !questionLoading && !question && !questionError && (
                <Empty text="点击「换一题」生成练习题目" />
              )}
              {!result && !questionLoading && !question && questionError && (
                <button className="btn btn-primary" onClick={nextQuestion}>
                  重试出题
                </button>
              )}

              {result && (
                <div className="result">
                  <div className="result-head">
                    <div className={`score-ring score-${result.evaluation.result}`}>
                      <div className="score-num">{Math.round((result.evaluation.score ?? 0) * 100)}</div>
                      <div className="score-unit">分</div>
                    </div>
                    <div className="result-summary">
                      <div className="result-line">
                        <b>评分结果：</b>
                        <Pill tone={result.evaluation.result === "correct" ? "green" : result.evaluation.result === "partial" ? "amber" : "red"}>
                          {result.evaluation.result === "correct" ? "正确" : result.evaluation.result === "partial" ? "部分正确" : "错误"}
                        </Pill>
                        <span className="muted tiny">
                          评分方式 {result.evaluation.grading_method} · 证据强度 {Number(result.evaluation.evidence_strength).toFixed(2)} · 评分置信度{" "}
                          {Number(result.evaluation.grading_confidence).toFixed(2)}
                        </span>
                        {result.evaluation.requires_review && <Pill tone="amber">需人工复核</Pill>}
                      </div>
                      <div className="result-feedback">{result.evaluation.feedback}</div>
                      {result.correct_answer && (
                        <div className="result-correct">
                          <b>参考答案：</b>
                          {result.correct_answer}
                        </div>
                      )}
                      {result.explanation && (
                        <div className="result-correct">
                          <b>解析：</b>
                          {result.explanation}
                        </div>
                      )}
                      {result.evaluation.error_candidates?.length > 0 && (
                        <div className="chips" style={{ marginTop: 8 }}>
                          {result.evaluation.error_candidates.map((e: any, i: number) => (
                            <span key={i} className="chip chip-danger">
                              可能错因：{typeof e === "string" ? e : e.type || e.label || JSON.stringify(e)}
                            </span>
                          ))}
                        </div>
                      )}
                      {result.evaluation.rubric_breakdown?.length > 0 && (
                        <div className="rubric">
                          {result.evaluation.rubric_breakdown.map((r: any, i: number) => {
                            const met = r.met ?? r.matched ?? r.hit ?? (Number(r.score) >= 0.75);
                            return (
                              <div key={i} className="rubric-row">
                                <span className="rubric-crit">{r.description || r.criterion || r.name || r.point || `要点 ${i + 1}`}</span>
                                <span className={`rubric-ok ${met ? "yes" : "no"}`}>{met ? "✓ 命中" : "✗ 未命中"}</span>
                                <span className="tiny muted">
                                  {r.weight != null ? `权重 ${r.weight}` : ""}
                                  {r.score != null ? ` · 得分 ${Number(r.score).toFixed(2)}` : ""}
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  </div>

                  {result.memory_updates?.length > 0 && (
                    <div className="memory-updates">
                      <div className="material-block-title">长期记忆更新</div>
                      {result.memory_updates.map((m: any, i: number) => (
                        <div key={i} className={`mem-update ${m.conflict_opened ? "conflict" : ""}`}>
                          <div className="mem-update-head">
                            <b>
                              {m.unit_title} · {m.dimension_zh}
                            </b>
                            <Pill tone={m.change_kind?.includes("conflict") ? "red" : m.change_kind === "updated" ? "indigo" : "slate"}>
                              {CHANGE_KIND[m.change_kind] || m.change_kind}
                            </Pill>
                            {m.conflict_opened && <Pill tone="red">⚠ 检测到矛盾证据，下一步优先诊断</Pill>}
                            {m.conflict_resolved && <Pill tone="green">冲突已解决</Pill>}
                          </div>
                          <div className="mem-update-body">
                            <MasteryBar label="作答前" value={m.before?.mastery} />
                            <span className="arrow">→</span>
                            <MasteryBar label="更新后" value={m.after?.mastery} />
                            <span className="tiny muted">
                              置信度 {(m.before?.confidence ?? 0).toFixed(2)} → {(m.after?.confidence ?? 0).toFixed(2)}
                              {m.claim ? ` · 声明 v${m.claim.version}（${m.claim.status}）` : ""}
                            </span>
                          </div>
                          {m.claim?.claim_text && <div className="claim-text">{m.claim.claim_text}</div>}
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="result-next">
                    {nextForDisplay?.all_completed ? (
                      <Notice kind="ok">🎉 全部任务已完成！可以前往学习中心查看整体学习情况，或到记忆管理回顾声明与事件。</Notice>
                    ) : nextForDisplay ? (
                      <>
                        <div className="next-head">
                          <span className="tiny muted">下一步推荐</span>
                          <span className={`action-badge action-${nextForDisplay.action}`}>{nextForDisplay.action_zh || ACTION[nextForDisplay.action] || nextForDisplay.action}</span>
                          {nextForDisplay.is_review && <Pill tone="amber">间隔复习</Pill>}
                          {nextForDisplay.consolidation && <Pill tone="amber">巩固</Pill>}
                          <b>{nextForDisplay.task?.title}</b>
                        </div>
                        <div className="next-rationale">{nextForDisplay.rationale}</div>
                      </>
                    ) : null}
                    <div className="inline-tools" style={{ marginTop: 10 }}>
                      {!nextForDisplay?.all_completed && nextForDisplay && (
                        <button className="btn btn-primary" onClick={followNext}>
                          {nextForDisplay.task_id && nextForDisplay.task_id !== taskId ? "跟随推荐，进入下一个任务 →" : "跟随推荐，继续学习当前任务 →"}
                        </button>
                      )}
                      <button className="btn" onClick={nextQuestion}>
                        再练一题
                      </button>
                      <button className="btn btn-ghost" onClick={() => setTab("qa")}>
                        有疑问？去问答
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </Card>
          )}

          {tab === "qa" && (
            <Card title="课程问答" subtitle="基于教材检索增强 + 相关单元学习记忆；回答附带引用来源">
              <form className="qa-form" onSubmit={askQuestion}>
                <textarea
                  className="input"
                  rows={2}
                  value={qaInput}
                  onChange={(e) => setQaInput(e.target.value)}
                  placeholder="例如：哈希表在什么情况下会退化？或者：我为什么总在查找这一块出错？"
                />
                <button className="btn btn-primary" disabled={!qaInput.trim() || qaLoading}>
                  {qaLoading ? "检索与生成中…" : "提问"}
                </button>
              </form>
              <ErrorBox error={qaError} />
              <div className="chips" style={{ marginBottom: 10 }}>
                {["哈希表冲突如何解决？", "快速排序最坏情况是什么？", "查找和哈希表有什么关系？"].map((s) => (
                  <button key={s} type="button" className="chip chip-btn" onClick={() => setQaInput(s)}>
                    {s}
                  </button>
                ))}
              </div>
              {qaHistory.length === 0 && <Empty text="还没有提问记录。回答会引用检索到的教材片段，并提示相关单元的学习状态。" />}
              {qaHistory.map((item, idx) => (
                <div key={idx} className="qa-item">
                  <div className="qa-q">问：{item.question}</div>
                  <div className="qa-a">{item.result.answer}</div>
                  {item.result.memory_note && <div className="qa-memory">🧠 {item.result.memory_note}</div>}
                  {item.result.related_units?.length > 0 && (
                    <div className="chips">
                      {item.result.related_units.map((u: any) => (
                        <span key={u.unit_id} className="chip chip-primary">
                          相关单元：{u.title}
                        </span>
                      ))}
                    </div>
                  )}
                  {item.result.citations?.length > 0 && (
                    <div className="citations">
                      {item.result.citations.map((c: any) => (
                        <div key={c.index} className="citation">
                          <div className="citation-head">
                            <span className="citation-no">[{c.index}]</span>《{c.document_title}》
                            {c.page ? ` · 第 ${c.page} 页` : ""}
                            {c.section ? ` · ${c.section}` : ""}
                            <span className="tiny muted"> · 相似度 {Number(c.score).toFixed(2)}</span>
                          </div>
                          <div className="citation-quote">“{c.quote}”</div>
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="tiny muted">模式：{item.result.mode === "llm" ? "LLM 生成" : "抽取式规则回答"}</div>
                </div>
              ))}
            </Card>
          )}
        </div>

        <aside className="classroom-side">
          <Card
            title="推荐下一步"
            subtitle="调度器综合目标、薄弱、不确定、遗忘、影响与时间成本"
            right={
              <button className="btn btn-sm btn-ghost" onClick={() => loadNext()} disabled={recLoading}>
                {recLoading ? "…" : "刷新"}
              </button>
            }
          >
            {!rec && recLoading && <Loading text="计算推荐中…" />}
            {rec && (
              <div className="rec">
                <div className="rec-action">
                  <span className={`action-badge big action-${rec.action}`}>{rec.action_zh || rec.action}</span>
                  <span className="action-code">{rec.action}</span>
                  {rec.is_review && <Pill tone="amber">复习</Pill>}
                  {rec.consolidation && <Pill tone="amber">巩固</Pill>}
                </div>
                {rec.task && (
                  <div className="rec-task">
                    <div className="strong">{rec.task.title}</div>
                    <div className="tiny muted">
                      {rec.task.unit_title} · {rec.task.level_zh} · {rec.task.estimated_minutes} 分钟
                      {rec.task.status !== "not_started" ? ` · ${TASK_STATUS[rec.task.status]}` : ""}
                    </div>
                  </div>
                )}
                <div className="rec-rationale">{rec.rationale}</div>
                {rec.state && (
                  <div className="rec-state">
                    <MasteryBar label={rec.state.dimension_zh || DIM_ZH[rec.state.dimension] || "掌握度"} value={rec.state.mastery} />
                    <div className="tiny muted">
                      置信度 {Math.round((rec.state.confidence ?? 0) * 100)}% · 证据 {rec.state.evidence_count ?? 0} 条
                      {rec.state.evidence_count ? ` · 距上次 ${Number(rec.state.days_since_update ?? 0).toFixed(1)} 天` : ""}
                      {rec.state.is_proxy ? " · 由较低维度推断" : ""}
                      {rec.state.conflict ? " · 存在冲突" : ""}
                    </div>
                  </div>
                )}
                {rec.priority && (
                  <div className="priority">
                    <div className="priority-head">
                      <span>优先级评分</span>
                      <b>{Number(rec.priority.score).toFixed(3)}</b>
                    </div>
                    <div className="tiny muted" style={{ marginBottom: 6 }}>
                      P = 0.25G + 0.23W + 0.15U + 0.15F + 0.12B − 0.10C
                    </div>
                    {PRIORITY_FIELDS.map((f) => {
                      const v = Number(rec.priority?.components?.[f.key] ?? 0);
                      return (
                        <div key={f.key} className="priority-row">
                          <span className="priority-label">
                            {f.label} <span className="muted">×{f.neg ? "−" : ""}{f.weight}</span>
                          </span>
                          <div className="priority-bar">
                            <div
                              className="priority-fill"
                              style={{
                                width: `${Math.min(100, Math.max(0, v * 100))}%`,
                                background: f.neg ? "#94a3b8" : "#4f46e5",
                              }}
                            />
                          </div>
                          <span className="priority-val">{v.toFixed(2)}</span>
                        </div>
                      );
                    })}
                  </div>
                )}
                {rec.task_id && rec.task_id !== taskId && (
                  <button className="btn btn-primary btn-block" onClick={() => selectTask(rec.task_id!)}>
                    切换到推荐任务
                  </button>
                )}
                {rec.all_completed && <Notice kind="ok">全部任务已完成。</Notice>}
              </div>
            )}
            {weakPoints.length > 0 && (
              <div className="weak-side">
                <div className="material-block-title">当前弱项</div>
                {weakPoints.slice(0, 4).map((w: any) => (
                  <button key={w.unit_id} className="weak-item" onClick={() => {
                    const t = current.tasks.find((x) => x.unit_id === w.unit_id);
                    if (t) selectTask(t.id);
                  }}>
                    <span className="strong">{w.unit_title}</span>
                    <span className="tiny muted">掌握度 {Math.round(w.average_mastery * 100)}% · {w.reasons.join("；")}</span>
                  </button>
                ))}
              </div>
            )}
          </Card>

          <Card title="先修根因诊断" subtitle="沿先修图谱回溯多跳，结合长期记忆定位上游原因">
            {diagnosisLoading && !diagnosis && <Loading text="正在诊断先修链…" />}
            {diagnosis && (
              <div className="diag">
                <div className="diag-summary tiny muted">{diagnosis.summary}</div>
                {(diagnosis.root_causes || []).length > 0 && (
                  <div className="diag-list">
                    {diagnosis.root_causes.slice(0, 4).map((rc: any, i: number) => (
                      <div key={rc.unit_id} className={`diag-item ${i === 0 ? "primary" : ""}`}>
                        <div className="diag-head">
                          <span className="strong">
                            {i === 0 ? "首要假设：" : ""}「{rc.unit_title}」
                          </span>
                          <Pill tone={rc.signals?.includes("conflict") || rc.signals?.includes("low_mastery") ? "red" : "amber"}>{rc.signal_zh}</Pill>
                        </div>
                        <div className="tiny muted">
                          {rc.hop === 1 ? "直接先修" : `${rc.hop} 跳先修`} · 路径 {rc.path?.join(" → ")} · {rc.probe_dimension_zh}掌握度{" "}
                          {Math.round((rc.mastery_at_update ?? rc.mastery ?? 0) * 100)}%
                        </div>
                        <div className="tiny">{rc.hypothesis}</div>
                        {rc.suggested_task_id && (
                          <div>
                            <button className="btn btn-sm" onClick={() => selectTask(rc.suggested_task_id)}>
                              去巩固「{rc.unit_title}」
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
                {(diagnosis.plan || []).length > 0 && (
                  <div className="diag-plan">
                    <div className="material-block-title">诊断与学习建议</div>
                    <ul className="bullet small">
                      {diagnosis.plan.map((s: string, i: number) => (
                        <li key={i}>{s}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="tiny muted">诊断方式：{diagnosis.used_llm ? "规则证据链 + LLM 摘要" : "规则证据链（离线）"}</div>
              </div>
            )}
          </Card>

          <Card title="学习任务" subtitle="点击切换任务；已完成任务也可用于复习">
            <div className="task-list">
              {current.tasks.map((t) => (
                <button
                  key={t.id}
                  className={`task-item ${t.id === taskId ? "active" : ""} status-${t.status}`}
                  onClick={() => selectTask(t.id)}
                >
                  <span className="task-order">{t.order_index + 1}</span>
                  <span className="task-item-main">
                    <span className="task-item-title">{t.title}</span>
                    <span className="task-item-meta">
                      {t.level_zh} · {t.estimated_minutes}′ · {CATEGORY[t.category] || t.category}
                    </span>
                  </span>
                  <span className={`badge task-${t.status}`}>{TASK_STATUS[t.status] || t.status}</span>
                </button>
              ))}
            </div>
          </Card>
        </aside>
      </div>
    </div>
  );
}
