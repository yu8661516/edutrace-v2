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

const ACTION_OPTIONS = Object.keys(ACTION);

const PRIORITY_FIELDS: { key: string; label: string; weight: number; neg?: boolean }[] = [
  { key: "goal_relevance", label: "目标相关 G", weight: 0.25 },
  { key: "weakness", label: "薄弱度 W", weight: 0.23 },
  { key: "uncertainty", label: "不确定度 U", weight: 0.15 },
  { key: "forgetting_risk", label: "遗忘风险 F", weight: 0.15 },
  { key: "downstream_impact", label: "后续影响 B", weight: 0.12 },
  { key: "time_cost", label: "时间成本 C", weight: 0.1, neg: true },
];

const SECTION_KIND_LABEL: Record<string, string> = {
  definition: "先抓住核心",
  concept: "顺着思路读",
  points: "必须掌握",
  example: "学会应用",
  warning: "避开误区",
  check: "检验理解",
};

/** 把讲解中的「关键术语」轻度高亮，避免大段纯文字带来的阅读疲劳。 */
function richText(text: string) {
  const parts = String(text || "").split(/(「[^」]{1,30}」)/g);
  return parts.map((part, i) =>
    /^「[^」]{1,30}」$/.test(part) ? (
      <strong key={i} className="mat-term">
        {part}
      </strong>
    ) : (
      part
    ),
  );
}

function paragraphClass(text: string, index: number, sectionId: string): string {
  if (sectionId !== "concept") return "mat-p";
  if (index === 0) return "mat-p mat-p-lead";
  if (/^(这些内容建立在|把上面的要点)/.test(text)) return "mat-p mat-p-note";
  return "mat-p";
}

function materialSections(m: any): any[] {
  if (Array.isArray(m?.sections) && m.sections.length) return m.sections;
  const secs: any[] = [];
  if (m?.definition) secs.push({ id: "definition", title: "概念定义", kind: "definition", text: m.definition });
  if (m?.explanation) {
    secs.push({
      id: "concept",
      title: "概念精讲",
      kind: "concept",
      paragraphs: String(m.explanation).split(/\n\s*\n/).filter((x: string) => x.trim()),
    });
  }
  if (m?.key_points?.length) {
    secs.push({
      id: "points",
      title: "关键要点",
      kind: "points",
      items: m.key_points.map((k: string, i: number) => ({ title: `要点 ${i + 1}`, text: k })),
    });
  }
  if (m?.example) secs.push({ id: "example", title: "示例与应用", kind: "example", paragraphs: [m.example] });
  if (m?.check_question) secs.push({ id: "check", title: "自我检查", kind: "check", paragraphs: [m.check_question] });
  return secs;
}

function MaterialContent({ material, onStartPractice }: { material: any; onStartPractice: () => void }) {
  const sections = materialSections(material);
  const generated =
    material.generated_by === "cache" ? "缓存复用" : material.generated_by === "llm" ? "LLM 生成" : "离线结构化讲义";
  const mastery = Math.round((material.state?.mastery ?? 0) * 100);
  const stage = material.state?.dimension_zh && material.state.dimension_zh !== "无学习证据"
    ? material.state.dimension_zh
    : "尚无学习证据";
  const scrollTo = (id: string) => {
    const el = document.getElementById(`mat-${id}`);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  return (
    <div className="material-v2">
      <div className="mat-hero">
        <div>
          <div className="mat-kicker">学习材料 · {material.action_zh || material.action}</div>
          <h2 className="mat-title">{material.title}</h2>
          <div className="mat-meta-row">
            <span className="mat-meta-chip">生成方式：{generated}</span>
            <span className="mat-meta-chip">当前维度：{stage}</span>
            <span className="mat-meta-chip">掌握度约 {mastery}%</span>
            {material.task?.estimated_minutes ? <span className="mat-meta-chip">建议 {material.task.estimated_minutes} 分钟</span> : null}
          </div>
        </div>
        {sections.length > 0 && (
          <div className="mat-toc" aria-label="本节内容导航">
            {sections.map((sec: any, i: number) => (
              <button key={sec.id || i} type="button" className="mat-toc-btn" onClick={() => scrollTo(sec.id || `sec${i}`)}>
                {String(i + 1).padStart(2, "0")} {sec.title}
              </button>
            ))}
          </div>
        )}
      </div>

      {material.action_note && (
        <div className="mat-guide">
          <span className="mat-guide-tag">本节怎么学</span>
          <span>{material.action_note}</span>
        </div>
      )}

      {Array.isArray(material.objectives) && material.objectives.length > 0 && (
        <div className="mat-objectives">
          <div className="mat-objectives-title">学完本节，你将能够</div>
          <ul>
            {material.objectives.slice(0, 4).map((o: string, i: number) => (
              <li key={i}>{o}</li>
            ))}
          </ul>
        </div>
      )}

      {material.rationale && (
        <details className="mat-why">
          <summary>为什么这样教？（推荐依据与学习状态）</summary>
          <p>{material.rationale}</p>
          {material.state?.conflict && <p>提示：当前存在矛盾证据，系统已优先安排诊断，请结合练习与自检如实作答。</p>}
        </details>
      )}

      <div className="mat-sections">
        {sections.map((sec: any, idx: number) => {
          const secId = sec.id || `sec${idx}`;
          const kind = sec.kind || sec.id || "concept";
          return (
            <section key={secId} id={`mat-${secId}`} className={`mat-section mat-kind-${kind}`}>
              <header className="mat-section-head">
                <span className="mat-section-no">{String(idx + 1).padStart(2, "0")}</span>
                <h3>{sec.title}</h3>
                {SECTION_KIND_LABEL[kind] && <span className="mat-section-tag">{SECTION_KIND_LABEL[kind]}</span>}
              </header>
              {sec.text && <p className="mat-definition">{richText(sec.text)}</p>}
              {Array.isArray(sec.extra) && sec.extra.length > 0 && (
                <div className="mat-definition-extra">
                  {sec.extra.map((x: string, i: number) => (
                    <span key={i}>{x}</span>
                  ))}
                </div>
              )}
              {Array.isArray(sec.paragraphs) &&
                sec.paragraphs.map((p: string, i: number) => (
                  <p key={i} className={paragraphClass(p, i, secId)}>
                    {richText(p)}
                  </p>
                ))}
              {Array.isArray(sec.items) && sec.items.length > 0 && (
                <div className="mat-items">
                  {sec.items.map((it: any, i: number) => (
                    <div className="mat-item" key={i}>
                      <div className="mat-item-no">{i + 1}</div>
                      <div className="mat-item-body">
                        {it.title && <div className="mat-item-title">{richText(it.title)}</div>}
                        <div className="mat-item-text">{richText(it.text)}</div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          );
        })}
      </div>

      {material.citations?.length > 0 && (
        <details className="mat-sources">
          <summary>教材原文与出处（{material.citations.length} 条）—— 回到原文核对</summary>
          <div className="citations">
            {material.citations.map((c: any, i: number) => (
              <div key={i} className="citation">
                <div className="citation-head">
                  <span className="citation-no">[{i + 1}]</span>《{c.document_title}》
                  {c.page ? ` · 第 ${c.page} 页` : ""}
                  {c.node_name ? ` · ${c.node_name}` : ""}
                </div>
                <div className="citation-quote">“{c.quote}”</div>
              </div>
            ))}
          </div>
        </details>
      )}

      <div className="material-actions">
        <button className="btn btn-primary" onClick={onStartPractice}>
          开始练习与作答 →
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
  const [actionOverride, setActionOverride] = useState("");
  const [material, setMaterial] = useState<any | null>(null);
  const [materialLoading, setMaterialLoading] = useState(false);
  const [materialError, setMaterialError] = useState<string | null>(null);
  const [materialTick, setMaterialTick] = useState(0);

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
    setMaterial(null);
    setQuestion(null);
    setResult(null);
    setQaHistory([]);
    setAnswer("");
    setActionOverride("");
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
      setActionOverride("");
      setTab("material");
    },
    [setSearchParams],
  );

  // 加载学习材料
  useEffect(() => {
    if (!currentId || !taskId) return;
    let cancelled = false;
    setMaterialLoading(true);
    setMaterialError(null);
    const url = `/api/courses/${currentId}/tasks/${taskId}/material${actionOverride ? `?action=${actionOverride}` : ""}`;
    getJSON(url)
      .then((m) => {
        if (!cancelled) setMaterial(m);
      })
      .catch((e) => {
        if (!cancelled) {
          setMaterial(null);
          setMaterialError(errText(e));
        }
      })
      .finally(() => {
        if (!cancelled) setMaterialLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [currentId, taskId, actionOverride, materialTick]);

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
  }, [currentId, taskId, result, materialTick]);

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
  }, [tab, currentId, taskId, question, result, submitting, materialTick]);

  const task = useMemo(() => current?.tasks.find((t) => t.id === taskId) || null, [current, taskId]);
  const unit = useMemo(() => current?.units.find((u) => u.id === (task?.unit_id ?? material?.task?.unit_id)) || null, [current, task, material]);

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
      setMaterialTick((x) => x + 1);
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
                  学习材料{" "}
                  {material?.action && <span className={`action-badge action-${material.action}`}>{material.action_zh || material.action}</span>}
                </span>
              }
              subtitle={
                material
                  ? `教学动作：${ACTION[material.action] || material.action} · 生成方式：${
                      material.generated_by === "cache" ? "缓存复用" : material.generated_by === "llm" ? "LLM 生成" : "离线结构化讲义"
                    } · 掌握度约 ${Math.round((material.state?.mastery ?? 0) * 100)}%`
                  : undefined
              }
              right={
                <div className="inline-tools">
                  <select
                    className="input input-sm"
                    value={actionOverride}
                    onChange={(e) => setActionOverride(e.target.value)}
                    title="指定教学动作（缺省由调度器决定）"
                  >
                    <option value="">动作：自动（按学情）</option>
                    {ACTION_OPTIONS.map((a) => (
                      <option key={a} value={a}>
                        指定：{ACTION[a]}（{a}）
                      </option>
                    ))}
                  </select>
                  <button className="btn btn-sm" onClick={() => setMaterialTick((x) => x + 1)}>
                    刷新
                  </button>
                </div>
              }
            >
              <ErrorBox error={materialError} />
              {materialLoading && <Loading text="正在按当前学情生成学习材料…" />}
              {!materialLoading && material && (
                <MaterialContent material={material} onStartPractice={() => setTab("practice")} />
              )}
              {!materialLoading && !material && !materialError && <Empty text="暂无材料" />}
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
