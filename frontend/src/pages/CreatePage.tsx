import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { errText, getJSON, postForm, postJSON } from "../api";
import { Card, ErrorBox, Notice } from "../components/ui";
import { DEPTH_ZH } from "../labels";
import { useApp } from "../store";
import type { CourseDetail } from "../types";

interface SampleFile {
  filename: string;
  title: string;
  description: string;
}

const PIPELINE = [
  {
    n: "01",
    name: "知识引擎",
    color: "#4f46e5",
    items: ["文档解析（Markdown / TXT / PDF / DOCX）", "通用本体抽取：概念、方法、公式、示例、误区", "实体对齐与多表述融合，保留来源可追溯"],
  },
  {
    n: "02",
    name: "课程引擎",
    color: "#0891b2",
    items: ["知识单元构建与先修关系闭包", "按目标 / 深度 / 时间预算编译课程", "核心必学 · 前置必学 · 拓展选学分类"],
  },
  {
    n: "03",
    name: "教学引擎",
    color: "#d97706",
    items: ["优先级调度与 11 种教学动作", "按需生成材料 / 题目并缓存", "长期记忆：证据更新、冲突消解、遗忘复习"],
  },
];

export default function CreatePage() {
  const navigate = useNavigate();
  const { applyDetail, refreshCourses } = useApp();

  const [samples, setSamples] = useState<SampleFile[]>([]);
  const [selectedSamples, setSelectedSamples] = useState<string[]>([]);
  const [sourceMode, setSourceMode] = useState<"samples" | "upload">("samples");
  const [files, setFiles] = useState<File[]>([]);
  const [title, setTitle] = useState("我的数据结构个性化课程");
  const [goal, setGoal] = useState("系统掌握排序、查找与哈希表，并应用于算法设计");
  const [depth, setDepth] = useState("apply");
  const [budget, setBudget] = useState(320);
  const [focus, setFocus] = useState("排序，查找，哈希表");
  const [busy, setBusy] = useState<"" | "create" | "seed">("");
  const [error, setError] = useState<string | null>(null);
  const [lastSeed, setLastSeed] = useState<string | null>(null);

  useEffect(() => {
    getJSON<{ samples: SampleFile[] }>("/api/samples")
      .then((d) => {
        const list = d.samples || [];
        setSamples(list);
        // 默认只勾选数据结构相关的三本教材（若存在）
        const ds = list.filter((s) => /数据结构/.test(s.title) || /数据结构/.test(s.filename));
        setSelectedSamples((ds.length ? ds : list.slice(0, 3)).map((s) => s.filename));
      })
      .catch((e) => setError(errText(e)));
  }, []);

  const focusTopics = useMemo(
    () => focus.split(/[,，、;；\n]+/).map((s) => s.trim()).filter(Boolean),
    [focus],
  );

  const canSubmit = sourceMode === "samples" ? selectedSamples.length > 0 : files.length > 0;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!canSubmit || busy) return;
    setError(null);
    setBusy("create");
    try {
      let detail: CourseDetail;
      if (sourceMode === "samples") {
        detail = await postJSON<CourseDetail>("/api/courses/from-samples", {
          title,
          goal,
          depth,
          time_budget_minutes: Number(budget),
          sample_files: selectedSamples,
          focus_topics: focusTopics,
          preferences: {},
        });
      } else {
        const fd = new FormData();
        fd.append("title", title);
        fd.append("goal", goal);
        fd.append("depth", depth);
        fd.append("time_budget_minutes", String(Number(budget)));
        fd.append("focus_topics", focusTopics.join(","));
        for (const f of files) fd.append("files", f);
        detail = await postForm<CourseDetail>("/api/courses", fd);
      }
      applyDetail(detail);
      await refreshCourses();
      navigate("/plan");
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy("");
    }
  }

  async function handleSeed() {
    if (busy) return;
    setError(null);
    setBusy("seed");
    try {
      const detail = await postJSON<CourseDetail>("/api/demo/seed", { force: true, user_id: 1 });
      applyDetail(detail);
      await refreshCourses();
      setLastSeed(
        `已载入演示课程 #${detail.id}「${detail.title}」，并模拟了 ${detail.seed?.simulated_answers ?? 0} 次作答历史。`,
      );
      navigate("/plan");
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy("");
    }
  }

  function toggleSample(name: string) {
    setSelectedSamples((prev) => (prev.includes(name) ? prev.filter((x) => x !== name) : [...prev, name]));
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">STEP 01 · 课程创建</div>
          <h1 className="page-title">从教材到个性化课程</h1>
          <p className="page-lead">
            上传教材、课件或讲义，EduTrace 会自动解析内容、抽取通用知识实体并融合为知识图谱，再依据你的学习目标、认知深度与时间预算自主编排课程。
            未配置大模型时自动使用离线规则引擎，全部功能可确定性复现。
          </p>
        </div>
        <div className="head-actions">
          <button className="btn btn-accent" onClick={handleSeed} disabled={!!busy}>
            {busy === "seed" ? "正在生成演示课程…" : "一键载入演示课程（含学习历史）"}
          </button>
          <div className="hint-text">演示课程使用内置 3 本数据结构教材，并模拟遗忘、薄弱与冲突场景。</div>
        </div>
      </div>

      <ErrorBox error={error} />
      {lastSeed && <Notice kind="ok">{lastSeed}</Notice>}

      <div className="grid-create">
        <Card title="新建课程" subtitle="选择资料来源并填写学习目标">
          <form onSubmit={handleSubmit} className="form">
            <div className="field">
              <label>课程标题</label>
              <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} required />
            </div>
            <div className="field">
              <label>学习目标</label>
              <textarea
                className="input"
                rows={2}
                value={goal}
                onChange={(e) => setGoal(e.target.value)}
                placeholder="例如：系统掌握排序、查找与哈希表，并应用于算法设计"
              />
            </div>
            <div className="field-row">
              <div className="field">
                <label>目标认知深度</label>
                <select className="input" value={depth} onChange={(e) => setDepth(e.target.value)}>
                  {Object.entries(DEPTH_ZH).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>时间预算（分钟）：{budget}</label>
                <input
                  type="range"
                  min={60}
                  max={1200}
                  step={20}
                  value={budget}
                  onChange={(e) => setBudget(Number(e.target.value))}
                />
                <div className="range-scale">
                  <span>60</span>
                  <span>600</span>
                  <span>1200</span>
                </div>
              </div>
            </div>
            <div className="field">
              <label>聚焦知识点（逗号分隔，留空表示全课程系统学习）</label>
              <input
                className="input"
                value={focus}
                onChange={(e) => setFocus(e.target.value)}
                placeholder="排序，查找，哈希表"
              />
              {focusTopics.length > 0 && (
                <div className="chips">
                  {focusTopics.map((t) => (
                    <span key={t} className="chip">
                      {t}
                    </span>
                  ))}
                </div>
              )}
            </div>

            <div className="field">
              <label>课程资料</label>
              <div className="seg">
                <button type="button" className={sourceMode === "samples" ? "active" : ""} onClick={() => setSourceMode("samples")}>
                  内置样例教材
                </button>
                <button type="button" className={sourceMode === "upload" ? "active" : ""} onClick={() => setSourceMode("upload")}>
                  上传文件（.md / .txt / .pdf / .docx）
                </button>
              </div>
            </div>

            {sourceMode === "samples" ? (
              <div className="sample-list">
                {samples.map((s) => (
                  <label key={s.filename} className={`sample-item ${selectedSamples.includes(s.filename) ? "checked" : ""}`}>
                    <input
                      type="checkbox"
                      checked={selectedSamples.includes(s.filename)}
                      onChange={() => toggleSample(s.filename)}
                    />
                    <div>
                      <div className="sample-title">《{s.title}》</div>
                      <div className="sample-desc">{s.description || s.filename}</div>
                    </div>
                  </label>
                ))}
                {samples.length === 0 && <div className="empty">样例目录为空</div>}
              </div>
            ) : (
              <div
                className="dropzone"
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  const list = Array.from(e.dataTransfer.files || []);
                  if (list.length) setFiles(list);
                }}
              >
                <input
                  type="file"
                  multiple
                  accept=".md,.markdown,.txt,.pdf,.docx"
                  onChange={(e) => setFiles(Array.from(e.target.files || []))}
                />
                <div className="dropzone-hint">
                  {files.length > 0
                    ? `已选择 ${files.length} 个文件：${files.map((f) => f.name).join("、")}`
                    : "点击选择或拖拽文件到此处；支持结构化 Markdown、纯文本、PDF 与 Word 文档"}
                </div>
              </div>
            )}

            <button className="btn btn-primary btn-lg" type="submit" disabled={!canSubmit || !!busy}>
              {busy === "create" ? "正在解析教材、融合图谱并编排课程…" : "构建个性化课程"}
            </button>
          </form>
        </Card>

        <div className="stack">
          <Card title="三引擎流水线" subtitle="知识驱动 · 可追溯 · 不依赖特定学科">
            <div className="pipeline">
              {PIPELINE.map((p) => (
                <div key={p.n} className="pipeline-step">
                  <div className="pipeline-badge" style={{ background: p.color }}>
                    {p.n}
                  </div>
                  <div>
                    <div className="pipeline-name">{p.name}</div>
                    <ul className="pipeline-list">
                      {p.items.map((it) => (
                        <li key={it}>{it}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              ))}
            </div>
          </Card>
          <Card title="设计要点">
            <ul className="bullet">
              <li>
                <b>不硬编码学科知识</b>：所有概念、关系与教学策略均来自通用抽取与图谱计算，经济学教材同样适用。
              </li>
              <li>
                <b>分清四类对象</b>：原始资料、领域知识图谱、教学课程与学习者状态各司其职；同一知识身份在不同教材中的表述会被融合并保留。
              </li>
              <li>
                <b>长期记忆以学习事件为唯一事实源</b>：掌握度声明按版本演进，矛盾证据会触发诊断而非简单相加。
              </li>
            </ul>
          </Card>
        </div>
      </div>
    </div>
  );
}
