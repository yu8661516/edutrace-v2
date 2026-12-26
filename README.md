# EduTrace V2 · 基于知识图谱与长期记忆的个性化教学智能体

> 郑州大学卓越工程师学院 · 选题六「基于知识图谱与长期记忆的个性化教学智能体」课程项目
>
> **知识引擎（教材 → 可追溯知识图谱） + 课程引擎（目标/深度/预算 → 个性化课程） + 教学引擎（按需讲解/出题/评分/长期记忆/自适应调度）**
>
> **GitHub 仓库**：<https://github.com/yu8661516/edutrace-v2> · 版本 2.0.0 · 最近更新 2026-12-26

**仓库简介**：EduTrace V2 是一个可直接运行的个性化教学智能体原型——把任意教材自动转换为带来源的知识图谱，按学习目标/认知深度/时间预算编译课程，并在每次作答后用证据驱动的长期记忆更新掌握度、识别冲突、安排诊断、巩固与复习。系统内置**账号机制**（注册/登录/退出，每个账号的课程、学习记录、长期记忆与推荐完全独立）；学习流程采用**教材原文优先**（默认展示单元对应的教材原文全文段落，支持多教材来源切换、术语高亮），**AI 精讲按需触发**（读不懂时再对整节/某段/选中片段请求「通俗解释 / 举个例子 / 联系先修 / 对比易混」，未配置大模型时诚实降级为离线结构化导读）；知识图谱整理的要点/示例/误区/自检作为次级 Tab。**练习作答（V2.4）**改为从图谱联系出题：利用前提条件、常见误区、示例与先修关系构造情境/辨析选择题，干扰项是把条件说反、落入误区或概念混淆等**确实错误**的表述（并带错因标签，仅服务端保留用于评分反馈）；应用/分析层也优先出选择题。默认离线确定性运行（无需任何 API Key），配置 OpenAI 兼容大模型后可启用知识抽取、实体对齐、材料、出题、评分与问答六个 LLM 环节，并自动回退。

**当前状态（V2.4）**：**55 项 pytest** 与 **165 项全链路 API 断言**全部通过；V2.4 出题器重做（图谱联系型选择题、干扰项错因标签、公开题目视图脱敏、LLM 出题门控）经 pytest、全链路断言与样例出题抽查验证；真实 LLM 与真实教材验证累计最终轮 71 次调用 0 失败（另完成 DeepSeek 单次材料探针与按需精讲探针：simple 255 字/3 段、contrast 305 字/3 段，均 0 失败）；账号注册/登录/数据隔离经 pytest、全链路断言与浏览器实测；课堂默认展示教材原文并支持按需精讲（离线/LLM 双路径、缓存与回退），经 pytest、全链路、浏览器与截图验证。真实教材上的先修关系推断仍较弱，详见 [`docs/LLM真实验证报告.md`](docs/LLM真实验证报告.md) 与 [`docs/测试报告.md`](docs/测试报告.md)。

EduTrace 是一个**学科无关**的个性化教学智能体原型：给定任意教材、课件或讲义，系统自动抽取通用知识实体、融合为带来源的知识图谱、按先修关系与学习预算编译课程，并在每次作答后依据证据更新长期记忆、识别矛盾、安排诊断与复习。

系统默认工作在**离线确定性规则模式**（无需任何 API Key），全部功能、评测与测试均可复现；配置 OpenAI 兼容大模型后，可在知识抽取、实体语义对齐、学习材料生成、题目生成、主观题评分与课程问答六个环节启用 LLM，失败时自动回退到离线规则（真实 LLM 验证见 [`docs/LLM真实验证报告.md`](docs/LLM真实验证报告.md)）。

![课程创建](docs/screenshots/01-create.png)

---

## 1. 功能总览（六个页面）

| # | 页面 | 路由 | 核心能力 |
|---|---|---|---|
| 01 | 课程创建 | `/create` | 选择内置样例教材或上传 `.md/.txt/.pdf/.docx`；填写学习目标、认知深度、时间预算（60–1200 分钟）、聚焦知识点；一键载入演示课程（含模拟学习历史） |
| 02 | 课程编排 | `/plan` | 展示编译报告（目标覆盖、分类、顺序、裁剪、告警）、教材与图谱统计、12 个教学任务；支持调整目标/深度/预算后**重编排**、删除课程 |
| 03 | 知识地图 | `/graph` | Cytoscape.js 交互式图谱；单元/全实体两种范围、掌握度/类型着色、三种布局、关系筛选、搜索定位；点击节点查看别名、多教材表述、来源引文、掌握度、冲突 |
| 04 | 智能课堂 | `/classroom` | 按学情推荐下一步（优先级分解、学习阶段徽章、已通过未掌握优先巩固）；默认展示教材原文、按需 AI 精讲；**练习作答：图谱联系型选择题（条件/误区/示例/先修）+ 错因反馈 → 长期记忆更新**；课程问答（RAG + 学习记忆上下文 + 引用）；**先修根因诊断卡片**（沿先修图最多 2 跳的根因、证据与诊断计划） |
| 05 | 学习中心 | `/learning` | 完成率、当前推荐、长期薄弱点、到期复习、待处理冲突、任务总览、最近教学干预与学习事件 |
| 06 | 记忆管理 | `/memory` | 每个单元×维度的掌握状态、声明版本历史（active/superseded/disputed/retracted）、冲突面板、人工修正（生成新声明版本）、遗忘、事件日志（类型筛选/分页） |

> 截图见 [`docs/screenshots/`](docs/screenshots)，完整设计说明见 [`docs/项目报告.md`](docs/项目报告.md)，评测原始结果见 [`docs/eval_results.md`](docs/eval_results.md)。

**文档导航**

| 文档 | 内容 |
|---|---|
| [`docs/项目说明书.md`](docs/项目说明书.md) | 完整项目说明书：选题对照、需求、架构、18 张表数据设计、四类引擎与公式、31 个 API、前端设计、部署与生产化路径 |
| [`docs/操作指南.md`](docs/操作指南.md) | 安装启动、六页面逐步操作（含界面字段与按钮）、典型场景演练、LLM 配置、数据维护、常见问题排查、复跑命令 |
| [`docs/测试报告.md`](docs/测试报告.md) | 测试环境与策略、55 项 pytest 用例清单、165 项全链路断言分组、浏览器走查、消融结果、一致性审计、缺陷记录与结论 |
| [`docs/项目报告.md`](docs/项目报告.md) | 项目报告：背景、需求、架构、算法、评测设计与分析、局限与参考文献 |
| [`docs/LLM真实验证报告.md`](docs/LLM真实验证报告.md) / [`llm_validation_results.json`](docs/llm_validation_results.json) | DeepSeek 真实调用验证：3 份真实教材建课、两本真实教材融合、教学六环节、困难对齐基准、个性化对照与局限 |
| [`docs/eval_results.md`](docs/eval_results.md) / [`docs/e2e_check_results.json`](docs/e2e_check_results.json) | 三组消融评测结果 / 全链路 API 检验 165 项明细 |

| 知识地图 | 智能课堂 | 记忆管理 |
|---|---|---|
| ![知识地图](docs/screenshots/03-graph.png) | ![智能课堂](docs/screenshots/04c-result.png) | ![记忆管理](docs/screenshots/06-memory.png) |

---

## 2. 快速开始

### 2.1 环境要求

- Python ≥ 3.9（开发验证环境 Python 3.9.5）
- Node.js ≥ 18（开发验证环境 Node 24 / npm 11）
- 无需数据库服务：默认 SQLite（`backend/data/edutrace.db`）

### 2.2 安装与启动

```powershell
# 1) 后端依赖
cd backend
python -m pip install -r requirements.txt

# 2) 启动后端（可选 --seed-demo 生成演示课程与模拟学习历史）
python run.py --seed-demo --port 8000
```

```powershell
# 3) 新开终端启动前端
cd frontend
npm install
npm run dev          # http://127.0.0.1:5173 ，/api 自动代理到 127.0.0.1:8000
```

打开 <http://127.0.0.1:5173>：

1. **注册 / 登录账号**：首次使用点「注册新账号」创建自己的用户名与密码（每个账号拥有独立的课程、学习记录与长期记忆）；也可在登录页点「填入演示账号」使用内置演示账号 `demo` / `edutrace2026` 查看预置演示课程；
2. 登录后自动进入「课程创建」页：点击 **一键载入演示课程（含学习历史）**（会在当前账号下生成一份演示课程），或填写表单点击 **构建个性化课程**；
3. 在左侧依次进入「课程编排 → 知识地图 → 智能课堂（先读教材原文 → 不懂再点 AI 精讲 → 练习作答 → 问答）→ 学习中心 → 记忆管理」。

后端交互式 API 文档：<http://127.0.0.1:8000/docs>。

> 如果 8000 端口已被占用：`python run.py --port 8001`，并在 `frontend/vite.config.ts` 中修改代理目标。
>
> 不想装前端依赖时，也可 `npm run build` 后直接预览 `frontend/dist`（仍需后端在 8000 运行）或由任意静态服务器托管。前端构建命令：`npm run build`（`tsc --noEmit && vite build`）。

### 2.3 可选：启用大模型

不配置任何变量时，`/api/health` 返回 `llm.mode = "heuristic"`，全部环节使用离线规则/模板。配置后自动启用（OpenAI 兼容 `/chat/completions`）：

| 环境变量 | 说明 |
|---|---|
| `EDUTRACE_LLM_API_KEY`（或 `OPENAI_API_KEY` / `DEEPSEEK_API_KEY` / `DASHSCOPE_API_KEY`） | API Key |
| `EDUTRACE_LLM_BASE_URL` | 默认 `https://api.openai.com/v1`（DeepSeek 实测用 `https://api.deepseek.com`，`/v1` 亦可） |
| `EDUTRACE_LLM_MODEL` | 默认 `gpt-4o-mini` |
| `EDUTRACE_LLM_PROVIDER` | `auto`（默认）或 `heuristic`（强制离线） |
| `EDUTRACE_LLM_TIMEOUT` | 默认 60 秒 |

LLM 参与环节：① 知识抽取（分批 + 章节标题约束）；② 实体对齐语义判别（严格四类判定、粒度保护、同名异义核验）；③ 学习材料生成；④ 题目生成与质量门控；⑤ 主观题评分；⑥ 课程问答。任何调用失败都会自动回退到离线规则；`GET /api/health` 的 `llm.calls/successes/failures/last_error` 暴露实际调用统计。

其他环境变量：`EDUTRACE_DB_URL`（默认 `sqlite:///backend/data/edutrace.db`，可指向 PostgreSQL）、`EDUTRACE_DATA_DIR`、`EDUTRACE_SAMPLE_DIR`。

### 2.4 测试与评测

```powershell
# 单元/接口测试（55 个）
python -X utf8 -m pytest backend/tests -q

# 消融评测（离线，约 15 秒，重新生成 docs/eval_results.json / .md）
python -X utf8 backend/run_eval.py

# 全流程 API 检验（约 1 分钟，独立临时数据库与端口 8012，写出 docs/e2e_check_results.json）
python -X utf8 backend/full_check.py

# 可选：真实 LLM 验证（需先配置 EDUTRACE_LLM_API_KEY / BASE_URL / MODEL；约 4 分钟、70+ 次调用）
python -X utf8 backend/run_llm_validation.py
python -X utf8 backend/run_personalization_check.py   # 个性化对照实验（离线）
```

Windows PowerShell 下建议设置 `$env:PYTHONIOENCODING='utf-8'` 以避免中文控制台乱码。

---

## 3. 系统架构

```
┌──────────────────────────── 前端 React + TS + Cytoscape.js（六页面） ────────────────────────────┐
│  /create        /plan           /graph            /classroom          /learning      /memory     │
└───────────────────────────────────────────────┬───────────────────────────────────────────────┘
                                                │ REST /api（JSON，Vite 代理）
┌───────────────────────────────────────────────▼───────────────────────────────────────────────┐
│ FastAPI（backend/edutrace/api/app.py）                                                          │
│   ┌──────────────── 知识引擎 ────────────────┐  ┌──────────── 课程引擎 ────────────┐            │
│   │ ingestion: parser → chunker → extractor   │  │ curriculum: unit_builder →          │            │
│   │ knowledge: ontology + fusion(对齐/融合)   │  │   prerequisite(闭包) → compiler      │            │
│   │ 通用本体 Concept/Principle/Proposition/   │  │ 目标解析 → 候选打分 → 闭包 → 分类 →   │            │
│   │ Method/Formula/Skill/Example/Condition/   │  │ 拓扑排序 → 时间分配/裁剪 → 任务拆解  │            │
│   │ Misconception/Resource；来源→片段→页码    │  │                                     │            │
│   └───────────────────────────────────────────┘  └───────────────────────────────────────┘     │
│   ┌──────────────────────────── 教学引擎 + 长期记忆 ────────────────────────────────────────┐     │
│   │ tutoring: scheduler(优先级/动作选择) · teaching(材料/题/评分编排) · classroom · qa       │     │
│   │ assessment: generator(题目生成/质量门控) · evaluators(客观/填空/数值/开放题规则与 LLM 评分)     │     │
│   │ memory: event_store · knowledge_tracing(BKT) · forgetting(半衰期) · claim_manager(版本)  │     │
│   │         engine(证据更新/冲突) · migration(跨课程迁移)                                    │     │
│   └──────────────────────────────────────────────────────────────────────────────────────────┘     │
│   SQLAlchemy ORM（models.py） → SQLite（原型） / PostgreSQL（生产）                                │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```

### 目录结构

```
backend/
  run.py                     启动脚本（--seed-demo / --port）
  run_eval.py                评测入口
  full_check.py              全流程 API 检验（独立临时库，165 项断言）
  run_llm_validation.py      真实 LLM 验证（真实教材/多教材融合/教学闭环/困难对齐）
  run_personalization_check.py 个性化教学对照实验
  fetch_openstax.py / fetch_libretexts.py  真实教材章节抓取（CC 许可）
  eval_materials/            真实教材验证语料与来源/许可说明
  requirements.txt
  sample_data/               内置样例教材（数据结构理论/实践/进阶 + 经济学原理，验证学科无关）
  edutrace/
    config.py  db.py  models.py  llm.py  pipeline.py  serializers.py  utils.py  seed_demo.py
    ingestion/               parser.py（md/txt/pdf/docx）  chunker.py  extractor.py（通用本体抽取）
    knowledge/               ontology.py  fusion.py（实体对齐与多表述融合）
    curriculum/              unit_builder.py  prerequisite.py  compiler.py
    assessment/              generator.py（出题+质量门控）  evaluators.py（评分）
    tutoring/                scheduler.py  teaching.py  classroom.py  qa.py
    memory/                  event_store.py  knowledge_tracing.py  forgetting.py  claim_manager.py  engine.py  migration.py
    evaluation/              metrics.py  kg_evaluation.py  curriculum_evaluation.py  memory_evaluation.py  runner.py  db_utils.py
    api/                     app.py  schemas.py
  tests/                     55 个 pytest 用例（抽取/对齐/课程/评分/记忆/课堂/诊断/API）
frontend/
  src/
    pages/                   CreatePage  PlanPage  GraphPage  ClassroomPage  LearningPage  MemoryPage
    components/              Layout.tsx  ui.tsx
    api.ts  types.ts  store.tsx  labels.ts  styles.css  App.tsx  main.tsx
docs/
  eval_results.md / .json    消融评测结果
  e2e_check_results.json     全流程 API 检验结果（165 项）
  llm_validation_results.json / personalization_check_results.json  真实 LLM 验证与个性化对照原始结果
  项目说明书.md 操作指南.md 测试报告.md LLM真实验证报告.md 项目报告.md
  screenshots/               六个页面实机截图（10 张）
  项目说明书.md               完整项目说明书（规格/架构/数据/算法/API）
  操作指南.md                 安装、启动、六页面操作、维护与排障
  测试报告.md                 测试范围、结果、缺陷与结论
  项目报告.md                 项目报告
```

---

## 4. 核心设计

### 4.1 四层数据对象严格分离

| 层 | 对应表 | 说明 |
|---|---|---|
| 原始资料 | `documents` / `document_chunks` | 教材原文、片段、页码、章节；只追加不改写 |
| 领域知识图谱 | `knowledge_nodes` / `knowledge_edges` / `knowledge_sources` | 通用本体实体、关系（先修/相关/对比/示例/误区/属于/related_to）、每条实体表述的来源引文 |
| 教学课程 | `knowledge_units` / `courses` / `course_tasks` / `task_dependencies` / `assessments` / `teaching_interventions` | 知识单元（=节标题级）→ 课程→ 分层任务 → 题目与教学干预；不同课程可有不同编排 |
| 学习者状态与长期记忆 | `learning_events` / `student_states` / `memory_claims` / `student_preferences` / `learning_plans` | 学习事件是唯一事实来源；掌握状态、声明版本均由事件驱动 |

### 4.2 知识引擎：通用本体 + 实体对齐融合

- **通用本体（与学科无关）**：`Concept 概念 / Principle 原理 / Proposition 命题 / Method 方法 / Formula 公式 / Skill 技能 / Example 示例 / Condition 条件 / Misconception 误区 / Resource 资源`。
- **解析**：Markdown / TXT 按标题与段落切分；PDF 用 PyMuPDF 提取文本与页码；DOCX 用 python-docx 提取段落与标题。片段保留章节、页码范围。
- **抽取**：规则/LLM 抽取 `定义：`、`**术语**`、`先修知识：`、`相关概念：`、`例/公式/常见误区：` 等结构，识别别名（"也称/又称/也叫/亦称/又叫/简称/别名"），生成带来源的实体与关系；节标题（`##`/`###`）标记为知识单元实体。
- **实体对齐与融合**：多本教材对同一知识的表述（如「哈希表」与「散列表」）合并为同一节点，同时保留每份表述（`meta.expressions`）与每条来源（`knowledge_sources`）。

融合候选评分（`knowledge/fusion.py`）：

```
S = α·S_semantic + β·S_name + γ·S_type + δ·S_relation     α=0.35, β=0.35, γ=0.15, δ=0.15
```

- `S_name`：规范名/别名精确匹配或字符 n-gram 相似度；`S_type`：本体类型一致性；`S_relation`：邻居/上下文关系重叠；`S_semantic`：字符/词面相似度或 LLM 判别；
- 分数 ≥ **0.86** 合并；合并时保留全部别名、来源与多表述（`merged_from`、`aliases_merged_total`）；
- 消融开关：`allow_merge`（B0）/ `allow_alias`+`allow_fuzzy`（B1）/ `allow_llm`（Ours）。

### 4.3 课程引擎：目标/深度/预算约束下的自动编排

1. **知识单元构建**（`unit_builder.py`）：以节标题实体为核心，聚合其定义、要点、方法、示例、误区与先修关系，估算基础难度与学习时长；生成单元的可观测学习目标与评测能力。
2. **先修关系**（`prerequisite.py`）：显式先修 + 语义/结构启发补边；`downstream_closure` 计算后续影响；编译器对选中单元做**先修闭包**，保证不漏前置。
3. **课程编译**（`compiler.py`）：
   - 解析学习目标（匹配单元名/别名/描述；泛化目标视为全课程）；
   - 候选打分：目标相关、中心度/先修覆盖、深度适配、预算成本；
   - 取目标单元 → 先修闭包 → 按预算与深度裁剪/替换（记录 `trimmed_target_unit_titles` 与告警）；
   - 分类为 **核心必学 `core` / 前置必学 `prerequisite` / 拓展选学 `extension`**；
   - 在子图上做**拓扑排序**（同层按目标相关与分类优先级打破平局），输出学习顺序；
   - 按深度拆解任务：`understand`→1 层；`apply`→ understand+apply；`analyze`→ understand+apply+analyze；总时长按 `LEVEL_TIME_WEIGHTS` 分配到各层级任务，再映射为「概念理解 / 应用练习 / 分析迁移」任务；记录 `task_dependencies`。
4. **重编排**（`POST /api/courses/{id}/replan`）：修改目标/深度/预算/聚焦点后重新编译任务，**保留学习状态与事件**，任务 id 尽量稳定复用，新增单元迁移既有记忆（见 4.5）。

### 4.4 教学引擎：调度 → 材料 → 题目 → 评分

**调度器优先级**（`tutoring/scheduler.py`，权重见 `config.PRIORITY_WEIGHTS`）：

```
P = 0.25·G + 0.23·W + 0.15·U + 0.15·F + 0.12·B − 0.10·C
```

| 分量 | 含义 |
|---|---|
| G `goal_relevance` | 任务所属单元目标相关度 |
| W `weakness` | 薄弱度（1 − 掌握度） |
| U `uncertainty` | 不确定度（1 − 置信度），证据少时优先试探 |
| F `forgetting_risk` | 遗忘风险 |
| B `downstream_impact` | 后续影响（该单元在依赖图下游被多少任务需要） |
| C `time_cost` | 相对时间成本 |

**动作选择**（11 种动作）：

| 动作 | 中文 | 触发条件（摘要） |
|---|---|---|
| `DIAGNOSE` | 诊断性提问 | 状态存在矛盾证据 `conflict` 或迁移后 `needs_verification`（最高优先级） |
| 巩固（`consolidation`） | 同任务巩固 | 任务已完成且有证据，但更新掌握度 `< 0.45`（「已通过但未掌握」）→ 先巩固，不直接推进新任务；任务/推荐 API 返回 `mastery_stage`（`not_started / learning / passed_low / passed / mastered / needs_diagnosis`）与 `consolidation` 标记 |
| `REVIEW` | 复习回顾 | 已完成任务对应状态满足 `mastery_at_update ≥ 0.50` 且 `forgetting_risk ≥ 0.12` |
| `INTRODUCE` | 新内容导入 | 目标相关任务尚未开始 |
| `EXPLAIN` / `DEMONSTRATE` / `HINT` / `REMEDIATE` / `PRACTICE` / `ASSESS` | 讲解/示范/提示/补救/练习/测评 | 依据任务状态与掌握度、置信度区间选择 |
| `ADVANCE` | 推进下一内容 | 当前任务已达标 |
| `REPLAN` | 重新规划 | 无可用任务或全部完成但目标未覆盖 |

优先级最高的候选任务决定目标，复习/巩固任务优先于新任务；若所有任务完成且无到期复习返回 `all_completed`。当硬性先修任务未完成时，推荐理由如实列出待完成先修。

**多跳根因诊断**（`tutoring/diagnosis.py`，`GET /api/courses/{id}/tasks/{tid}/diagnosis`）：沿先修图最多检查 2 跳先修单元，对每个 单元×当前维度 汇总信号（`missing_evidence 0.55 / needs_verification 0.62 / weak_mastery 0.68 / conflict 0.90 / low_mastery 0.95 / forgetting_risk 0.45`），按 `signal × hop_weight(1.0, 0.72)` 排序给出 `root_causes[]`（信号、掌握度、路径、证据说明、建议任务）、首要假设、诊断与学习计划及建议探测/任务；LLM 仅用于可选摘要，结论由确定性规则与证据决定。前端课堂右栏「先修根因诊断」卡片展示。

**按需生成与缓存**（`teaching.py`）：

- **学习材料 V2（结构化讲义，`material_version=v2`，叙述修订 `material_revision=v2.2`）**：输出清晰分节的 `sections`：`definition` 概念定义、`concept` 概念精讲、`points` 关键要点（结构化 `{title,text}`）、`example` 示例与应用、`pitfalls` 常见误区、`check` 自我检查；学情与动作提示单独放在 `action_note`，推荐依据放在 `rationale`；教材原文与出处单独折叠展示。**概念精讲为承接定义的连贯行文**（不是要点拼接）：按「关键概念逐句展开（自然过渡）→ 具体操作/方法 → 先修联系 → 过渡到示例与误区」组织，去掉「下面从…展开」「从不同侧面」「教材首先给出了 N 个」等套话与重复标点，不重复定义、不复述示例/误区全文；离线正文通常 300–450 字（视教材细节多少而定，另配结构化要点、示例、误区与原文分节），术语以「」标注并在前端高亮，首段加导语样式、结尾提示为浅色注释块。LLM 模式要求写成一节能顺着读下去的连贯讲义（3–5 段、500–900 字、段间自然承接），不足 150 字或要点少于 2 条时自动回退离线结构化讲义；仍保留 `explanation`、`key_points`、`example`、`check_question` 兼容字段。缓存键带修订号（`v2.2:{动作}:{掌握度桶}:{冲突}:{代理}`），同一状态命中缓存复用（`generated_by = cache`）。
- 题目（**V2.4 重做**）：见 4.10「练习题：从图谱联系出题与错因标签」。按任务层级/维度/难度从前提条件、常见误区、示例与先修关系构造选择题；经**质量门控**（选项数、非空/不重复、答案在选项中、干扰项错因标签、禁止照抄定义、答案泄露等）后才投放，记录 `quality` 与 `meta.question_style`。
- 评分（`assessment/evaluators.py`）：客观题按选项/文本匹配，选错时读取该干扰项的 `error_type` 并写入反馈与 `error_candidates`（如「把适用条件/方向/性质说反」）；填空题按可接受答案规范化匹配；数值题按容差比较；简答题/开放题按评分要点做关键词/词项覆盖度（`rubric_keyword`）或 LLM 评分（`rubric_llm`）。**未实现代码执行沙箱与测试用例验证**：`code` 类型题目仅按开放题评分细则处理。统一输出 `score / result / evidence_strength / grading_confidence / requires_review / feedback / error_candidates / rubric_breakdown`。低置信或答案有歧义时标记 `requires_review`，且**不直接完成任务**。
- 任务状态：`passed = score ≥ 0.70 且无需复核`；通过则 `completed` 并写 `task_completed`；已完成任务再次失败则重开 `in_progress` 并写 `task_reopened`；否则 `in_progress`。
- 课程问答（`tutoring/qa.py`）：检索教材片段（向量/词法混合检索）+ 匹配相关单元 + 注入学习记忆上下文（掌握度、冲突、薄弱提示），回答附带引用与 `memory_note`；LLM 不可用时使用抽取式回答。

### 4.5 长期记忆：证据驱动、声明版本化、冲突消解、遗忘与迁移

**三层记忆**：① 原始证据层（`learning_events`，只追加）；② 知识状态层（`student_states`，每个 单元×维度 一行：`remember / understand / apply / analyze`）；③ 教学经验层（`teaching_interventions`、`assessments`、`memory_claims`）。

**证据更新（`memory/engine.py`）**

1. 先按经过天数对现状做遗忘衰减；
2. 依证据方向与可靠性判断是否触发冲突；
3. 否则用证据加权 BKT 更新掌握度：

```
reliability r = evidence_strength × grading_confidence
观测似然：P(obs|已掌握) = 0.90·s + 0.10·(1−s)；P(obs|未掌握) = 0.20·s + 0.80·(1−s)
似然比 LR = P(obs|已掌握) / P(obs|未掌握)，有效 LR^r
后验 odds' = odds × LR^r；posterior = odds' / (1 + odds')
学习转移：m' = posterior + (1 − posterior) × 0.05 × r
置信度：c' = c + (0.25·r + 0.02·evidence_strength)·(1 − c)
```

- 首次证据前先验 `PRIOR = 0.30`；`evidence_strength` 来自题型与作答质量，`grading_confidence` 来自评分方式；
- 每条证据都生成一个新版本声明（`memory_claims.version` 递增）：常规更新时旧 `active` 声明被 `superseded`，新声明 `active`；冲突期间旧 `active` 声明暂留，另新增一条 `disputed` 声明，待确认或误报后分别处理（见下）；
- 仅**有效间隔复习**增加 `review_count`：距上次证据 ≥0.5 天且得分 ≥0.70（同日刷题或答错不延长半衰期）；
- 冲突后状态与学习阶段的对应、巩固规则与阶段阈值（`CONSOLIDATION_THRESHOLD=0.45`、`MASTERY_READY_THRESHOLD=0.80` 等）见 `memory/status.py` 与 `docs/项目说明书.md`。

**遗忘与复习（`memory/forgetting.py`）**

```
半衰期 H = 5 + 10·mastery + 3·min(review_count, 5)    （天）
衰减：m(t) = 0.05 + (m₀ − 0.05) · 0.5^(days / H)
遗忘风险：risk = m₀ · (1 − 0.5^(days / H))
```

所有读取（`view_state`）都返回按当前时间衰减后的掌握度，而 `mastery_at_update` 保留更新时刻值；调度器对已完成且 `mastery ≥ 0.50`、`risk ≥ 0.12` 的维度生成 `REVIEW`。

**冲突检测与消解（两阶段，声明生命周期）**

- **触发条件**：证据可靠性 `r ≥ 0.42` 且满足以下之一：
  - `mastery ≥ 0.50 且 score ≤ 0.25` → `high_to_low`；
  - `mastery ≤ 0.38 且 score ≥ 0.85` 且**该状态已有 ≥2 条先前证据** → `low_to_high`（低掌握新手首次答错后再答对不触发冲突，避免误报；已有较多低掌握证据时才视为异常高可信证据）；
  - 已有证据且非待验证状态。
- **打开冲突**：不立即推翻旧判断——旧 `active` 声明暂留，仅以 `r × 0.25` 保守更新状态并降低置信度；同时新增一条 `disputed` 声明（记录冲突方向、矛盾证据与旧判断文本），设置 `conflict=True, needs_verification=True`，写 `memory_conflict` 事件；下一步调度强制 `DIAGNOSE`。此期间同一 单元×维度 仍是「一条 active + 一条 disputed」；
- **待验证状态下的下一条证据**：
  - 与「新方向」一致 → 确认新状态：`disputed` 声明与旧 `active` 声明均 `superseded`，新建 `active` 声明，写 `memory_conflict_resolved(confirmed_new_state)`；
  - 与「旧声明」一致 → 判定误报：`disputed` 声明 `retracted`，旧 `active` 声明被基于新证据的 `active` 声明替代（`superseded`），写 `memory_conflict_resolved(false_alarm)`；
  - 其他（弱/中性证据）→ `conflict_pending`，保持待验证。
- **人工修正**（`POST /api/courses/{id}/memory/correct`）：直接设置掌握度、生成 `active` 声明并解决待处理冲突，写 `memory_corrected`；可选 `source` 区分教师审核（默认 `teacher`，confidence=0.98）与学生自述（`student`/`self`，0.72），记录在事件与声明 meta 中；**遗忘**（`.../forget`）移除状态并作废声明，写 `memory_forgotten`，均保留审计。
- **事件链重放校验**（`memory/replay.py`）：仅凭 `memory_updated` 事件按 BKT 公式独立重算每条更新后的掌握度、允许迁移/修正带来的基线变化，并校验声明版本递增；`full_check.py` J15 与 pytest 均验证。

**跨课程迁移（`memory/migration.py`）**：新建课程时按单元规范名/别名精确匹配，将同用户既有课程的状态复制过来：认知深度相同则直接沿用（`inherit`）；要求更深则作为参考记忆（`reference`）并标记 `needs_verification`，首次遇到时由调度器安排 `DIAGNOSE` 验证后再沿用。写 `memory_migrated` 事件。**同名异义保护**：若新旧单元描述的词项覆盖率 <0.10（疑似同名但含义不同），则跳过迁移，避免错误先验污染新课程。

### 4.6 数据库表（SQLAlchemy）

`users`、`courses`、`documents`、`document_chunks`、`knowledge_nodes`、`knowledge_edges`、`knowledge_sources`、`knowledge_units`、`course_tasks`、`task_dependencies`、`assessments`、`learning_events`、`student_states`（唯一约束 `user_id, course_id, unit_id, dimension`）、`memory_claims`、`teaching_interventions`、`student_preferences`、`learning_plans`。

当前原型使用 SQLite。生产化路径：切换 `EDUTRACE_DB_URL` 到 PostgreSQL，`document_chunks.embedding` 改为 `pgvector` 列并建 HNSW 索引；图查询可选用 Neo4j/Apache AGE，或直接在 PostgreSQL 上以递归 CTE 完成先修闭包与下游影响计算；事件表按时间分区，声明表用唯一部分索引保证「每个 单元×维度 仅一个 active 声明」。

### 4.7 主要 API

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/health` `/api/meta` `/api/samples` | 健康检查（含 LLM 状态与调用计数）、枚举元数据、样例教材清单（公开） |
| POST | `/api/auth/register` `/api/auth/login` `/api/auth/logout`；GET `/api/auth/me` | 账号注册（自动登录）/ 登录 / 退出 / 当前用户（Bearer Token） |
| GET | `/api/users` | 登录后返回公开用户列表（仅 id / 名称 / 用户名） |
| POST | `/api/courses`（multipart） `/api/courses/from-samples` | 上传教材或选用样例构建课程（归属当前登录账号） |
| GET | `/api/courses` `/api/courses/{id}` | 课程列表 / 课程详情（单元、任务、编译报告、资料、图谱统计、迁移记录） |
| POST | `/api/courses/{id}/replan` | 调整目标/深度/预算后重编排 |
| DELETE | `/api/courses/{id}` | 删除课程及其文档、图谱、任务、记忆与事件（同步清理上传的源文件） |
| GET | `/api/courses/{id}/graph` | 图谱（节点/边/来源/多表述，附单元掌握度与冲突标记） |
| GET | `/api/courses/{id}/tasks/{tid}/reading` | 原文优先学习视图：单元关联的教材原文全文段落（多来源/章节/页码）、术语高亮、离线辅助要点（不调用 LLM） |
| POST | `/api/courses/{id}/tasks/{tid}/explain` | 按需精讲：整节/某段/选中片段 × simple/example/prereq/contrast；LLM 成功缓存、未配置/失败/过短回退离线导读；不写掌握度 |
| GET | `/api/courses/{id}/tasks/{tid}` `/material?action=` | 任务详情 / 遗留的整节结构化讲义（六节，仍兼容） |
| POST | `/api/courses/{id}/tasks/{tid}/question?purpose=` | 按需出题（含质量门控） |
| POST | `/api/courses/{id}/tasks/{tid}/answer` | 提交作答 → 评分 → 记忆更新 → 下一步推荐 |
| GET | `/api/courses/{id}/next` | 当前推荐 + 薄弱单元 |
| POST | `/api/courses/{id}/ask` | 课程问答（RAG + 记忆上下文） |
| GET | `/api/courses/{id}/learning-center` | 学习中心聚合数据 |
| GET | `/api/courses/{id}/memory` `/memory/events` `/interventions` | 记忆状态与声明、事件日志、干预记录 |
| POST | `/api/courses/{id}/memory/correct` `/memory/forget` | 人工修正 / 遗忘 |
| POST | `/api/demo/seed` | 生成演示课程与模拟学习历史 |

交互式文档：`/docs`（Swagger UI）。除 `/api/health`、`/api/meta`、`/api/samples`、`/api/auth/register`、`/api/auth/login` 外，其余接口均需请求头 `Authorization: Bearer <token>`；访问不属于当前账号的课程统一返回 404。

### 4.8 账号与数据隔离（V2.1）

- **注册 / 登录**：`POST /api/auth/register`（用户名 3–24 位中英文/数字/下划线/连字符，密码 ≥6 位；成功后直接返回 Bearer Token 并自动登录）、`POST /api/auth/login`、`GET /api/auth/me`、`POST /api/auth/logout`。
- **密码与会话安全**：密码使用 PBKDF2-HMAC-SHA256（120,000 次迭代 + 随机盐）保存；登录令牌为随机 32 字节 URL-safe 字符串，数据库仅存其 SHA-256 摘要，默认 30 天过期，可退出撤销。
- **全链路数据隔离**：`users.id → courses.user_id → tasks / knowledge / student_states / memory_claims / learning_events / auth_sessions` 严格按当前登录用户过滤；新建课程、演示种子、重编排、作答、材料、问答、记忆修正/遗忘等均以 Token 解析出的用户为准，客户端传入的 `user_id` 不再生效；跨账号访问他人课程及其子资源统一返回 404。
- **前端**：未登录时只显示账号页（登录 / 注册 / 演示账号快捷填入）；登录后顶栏显示当前用户与「退出登录」，切换账号会清空课程选择并重新加载该账号的课程；401 时自动退出到登录页。
- **内置演示账号**：`demo` / `edutrace2026`（用户 #1，旧版无用户名/密码的演示学习者数据会在启动时自动接管）。演示账号数据所有访客共享，适合快速查看预置演示；个人学习建议注册独立账号。

### 4.9 原文优先学习与按需精讲（V2.3）

- **默认先读教材原文**：`GET /api/courses/{id}/tasks/{tid}/reading` 从 `document_chunks.text` 按 `unit.source_refs` 取出当前单元对应章节的**完整原文段落**（不再截断到 300 字、也不再只给 Top-4 引文），按来源教材分组（多教材用来源 Tab 切换），返回 `document_title / section / chapter / page / paragraphs[]`、术语高亮列表 `terms`（单元名、别名与细粒度实体名/别名）、离线辅助要点 `supplements`（关键要点、示例、误区、自检）及推荐状态。接口不调用 LLM，仅在任务未完成时置 `in_progress`（不产生掌握度证据）。旧数据若缺 `chunk_id`，依次回退到同课程章节匹配或抽取引文（`fallback=true`）。
- **按需 AI 精讲**：`POST /api/courses/{id}/tasks/{tid}/explain`，请求 `{mode, source_chunk_id?, paragraph_index?, selection?}`：
  - 目标可为整节原文、某一段（`paragraph_index`）或用户选中的原文片段（`selection`，≤1500 字）；模式 `simple 通俗解释 / example 举个例子 / prereq 联系先修 / contrast 对比易混`；
  - 未配置 LLM 或调用失败/输出过短（<40 字）时返回 **离线结构化导读**（`explained_by="offline_guide"`，明确标注「当前未启用大模型…不是 AI 生成内容」）：按模式复用教材定义、匹配术语、原文示例、先修单元或常见误区，不编造；
  - LLM 提示词要求「只用给出的原文与单元信息、不替代原文、先点明这段在讲什么再顺着解释」，输出 2–4 个连贯短段（150–400 字）+ 一句话 `takeaway`；`explained_by="llm"` 时按（模式, 源块, 段落, 选中文本）缓存（每任务最多 24 条，命中 `cached=true`）；
  - 每次实际生成记录一条 `TeachingIntervention(action="EXPLAIN", meta.kind="on_demand_explain")`，**不写学习事件、不改变掌握度**；精讲面板与原文并排/上下展示，并带「请以原文为准」说明。
- **前端**：学习材料 Tab 默认子视图「① 教材原文」——来源教材切换、文档/章节/页码、段号 + 原文段落 + 术语高亮、每段「精讲这段」、选中文字（≥6 字）后可点「解释选中片段」、模式切换与「AI 精讲本节原文」，下方显示精讲面板（模式/目标/LLM 或离线徽章/缓存标记/一句话记住/参考原文/说明）；「② 要点 · 示例 · 误区 · 自测」为离线辅助 Tab；原 `/material` 六节讲义接口与测试保留兼容。

### 4.10 练习题：从图谱联系出题与错因标签（V2.4）

**旧版问题**：`understand` 层离线选择题固定为「下列关于「X」的描述，哪一项最准确？」，正确项为本单元定义、干扰项为其它单元的 `description`——四个选项其实都是正确概念解释，只需背定义/关键词配对；应用/分析层又直接退化为关键词覆盖的开放简答题，练习没有考查条件、误区、示例与先修之间的联系。

**V2.4 离线出题（`assessment/generator.py::_deterministic_question`）**：读取单元关联的细粒度知识点（`Method/Formula/Example/Condition/Misconception/Concept` 等）与先修单元，按层级轮换可用的联系型题型，连续「换一题」出现不同题型而非重复旧模板：

| 题型 `question_style` | 考查联系 | 正确项来源 | 干扰项来源（带 `error_type`） |
|---|---|---|---|
| `condition` | 适用前提/条件 | `Condition` 或名称含前提/条件/约束的知识点 | 把条件关键限定说反（顺序↔链式、有序↔无序、一端↔两端、必须↔不必等，`wrong_condition`）；本单元误区（`misconception`）；其它单元条件（`concept_confusion`） |
| `misconception_detect` | 识别常见误区 | 误区错误说法（`claim`） | 本单元正确表述/纠正（`concept_confusion`） |
| `misconception_correct` | 针对错误认识给出正确理解 | 误区纠正（`correction`） | 纠正的限定反转（`wrong_condition`）；顺着误区坚持（`misconception`）；其它误区的说法/纠正；本单元定义变体；正确但答非所问的表述（`irrelevant`） |
| `example_match` | 示例与概念对应 | 本单元 `Example` | 其它单元示例（`concept_confusion`） |
| `prereq_link` / `prereq_link_not` | 先修关系（单先修问「哪项是先修」，多先修问「哪项不是」） | 先修单元 / 非先修单元 | 课程内其它单元或其先修（`concept_confusion`） |
| `fact_choice` | 无上述联系可用时的兜底 | 单元定义/核心概念 | 定义反转、误区、其它知识点、通用错误说法（仅作末尾兜底） |

- 层级顺序：`understand` 优先条件→误区识别→示例→先修→误区纠正；`apply` 优先误区纠正→条件→示例→先修；`analyze` 优先先修联系→误区纠正→条件→示例。全部先收集可用题型再按变体轮换；仅当无任何可用知识点时才回退旧版 `fill_blank`（理解层）或 `short_answer` 开放题（应用/分析层，保留规则评分细则）。
- **干扰项错因标签**：离线选项的干扰项带 `error_type ∈ {misconception, wrong_condition, concept_confusion, irrelevant}`，正确项不带；标签只存在服务端 `Assessment.options`，`public_question()` 仅下发 `key/text`，避免向学生泄露答案或错因提示；`meta.question_design` 记录层级、题型、使用实体数、是否有条件/误区/示例与已标记干扰项数。
- **评分反馈联动**：客观题选错时，`_eval_objective` 读取所选选项的 `error_type`，在 `feedback` 中说明错因（如「你选择的选项错在：把适用条件/方向/性质说反」），`error_candidates[0].type` 沿用该错因并保留 `chosen_error_type`，供教师/学习中心与后续诊断参考。
- **LLM 出题（配置大模型后）**：提示词要求按层级出情境/辨析型选择题、4 个互不相同选项、3 个干扰项「看似合理但确实错误」且**每个干扰项带合法 `error_type`**；质量校验会拒绝：旧式「最准确描述」题干、照抄本单元 `description` 的任何选项、任一干扰项照抄课程内单元描述原句、干扰项缺少/非法 `error_type`、正确项原句出现在题干、选项重复/空/非 4 个；任一不通过即回退离线题。模型给出的选项顺序会重排为 A–D 并保留干扰项 `error_type`（正确项不保留）。
- **实测样例（离线，样例课程）**：「栈」理解层依次得到误区识别（选出「只有递归会用到栈」）、示例匹配（括号匹配情境）、先修关系题；「查找」条件题正确项「数据必须采用顺序存储结构并且已按关键字有序排列」，干扰项为「链式存储」「无序」「不必」等条件反转；应用层「查找」误区纠正题把「数据无序且支持随机访问」等作为干扰项。
- **局限（如实说明）**：离线生成是通用启发式模板，条件/误区/示例/先修题的**题干仍会点名本单元**，`example_match` 与 `prereq_link` 更接近「示例/关系识别」而非复杂真实情境；没有自动构造数值/代码计算题，也没有按难度做参数化题目生成；`_MUTATION_PAIRS` 只覆盖少量通用反义限定词，缺少可反转词时依赖其它误区/表述作干扰项。更丰富的场景与跨知识点推理依赖 LLM 出题（已做提示词与门控的 FakeLLM 单测，V2.4 未重新执行真实 LLM 出题探针，详见测试报告与局限）。

---

## 5. 评测结果（消融）

评测脚本 `backend/run_eval.py` 在临时 SQLite 库上运行，**不依赖前端**。未配置 LLM Key 时实测方案标记为 **Ours-heuristic**（规则融合，与 `B2 无 LLM 规则融合` 相同）；**Ours+LLM** 是完整设计方案的名称，配置 Key 后重跑才会启用 LLM 语义判别。真实 LLM 接入验证见 5.4 与 [`docs/LLM真实验证报告.md`](docs/LLM真实验证报告.md)。详细表格见 [`docs/eval_results.md`](docs/eval_results.md)。

> 指标含义限定：**对齐 F1** 是跨教材同一知识身份在 11 个正例对上的 P/R/F1，**单元抽取 F1** 是 26 个节级单元与金标准的匹配，两者评测对象不同；**来源可追溯率** 仅说明引文能在原文片段定位（证据位置有效），不代表抽取的知识、关系或教学结论一定正确——知识正确性需人工审查（见真实教材验证报告）。

### 5.1 知识引擎：对齐融合消融与可追溯性

语料为 3 本数据结构教材（理论/实践/进阶），金标准为 26 个单元级实体与 7 个跨教材同一知识身份簇（11 个正例对）。

| 方案 | 对齐 P | 对齐 R | 对齐 F1 | 误合并对数 | 节点数 | 边数 | 来源可追溯率 |
|---|---|---|---|---|---|---|---|
| B0 关键词无融合 | 0.000 | 0.000 | 0.000 | 0 | 148 | 135 | 100% |
| B1 仅规范名精确匹配 | 1.000 | 0.818 | 0.900 | 0 | 124 | 135 | 100% |
| B2 无 LLM 规则融合 | 1.000 | 1.000 | 1.000 | 0 | 123 | 133 | 100% |
| Ours-heuristic（规则融合，本次实测） | 1.000 | 1.000 | 1.000 | 0 | 123 | 133 | 100% |

- 单元抽取 P/R/F1 = 1.000（TP=26，FP=0，FN=0）；
- B1 唯一漏掉的是「教材A·哈希表 = 教材B·哈希表 = 教材C·散列表」——教材 C 以别名「散列表」表述，说明别名与语义融合的价值；
- 148/148 条来源引文可在原文片段定位（100%），17/17 个单元节点均有来源，21 个多教材节点全部保留 ≥2 份不同表述。

### 5.2 课程引擎：6 个场景（17 个候选单元）

| 编排器 | 平均目标覆盖率 | 平均先修违规率 | 平均先修闭包完整率 | 平均时间偏差 | 预算可行率 | 先修违规总数 |
|---|---|---|---|---|---|---|
| B0 教材目录顺序 | 50.0% | 0.0% | 100.0% | 7.2% | 100% | 0 |
| B1 目标直选（忽略先修） | 100.0% | 25.6% | 84.6% | 5.2% | 100% | 13 |
| **Ours 自主编排（先修闭包+拓扑）** | **100.0%** | **0.0%** | **100.0%** | 10.7% | 100% | **0** |

- B0 按目录顺序会在时间预算内漏选目标单元（S1、S5 覆盖率 0%，S2/S4 仅 50%）；
- B1 直接选目标单元但忽略先修，平均 25.6% 的先修关系违规；
- Ours 目标覆盖率与先修约束同时达到 100%，平均时间偏差 10.7%（多为预算有余量时保留完整闭包所致）。

### 5.3 记忆引擎：追踪、遗忘校准与冲突消解

**追踪精度**（100 名模拟学习者 × 2 单元 × 12 次作答 = 1200 条证据；真实掌握度均值 0.295，掌握率 8.5%）：

| 方法 | 追踪 MAE ↓ | RMSE ↓ | 掌握判定准确率 ↑ | 掌握判定 F1 ↑ | 长间隔作答前校准 MAE ↓ | 长间隔预测偏差 ↓ |
|---|---|---|---|---|---|---|
| B0 带先验累计平均 | 0.1352 | 0.1720 | 90.1% | 0.191 | 0.1816 | +0.1739 |
| B1 纯 BKT（不建模遗忘） | 0.1406 | 0.2033 | 85.4% | 0.340 | 0.1745 | +0.1363 |
| **Ours（BKT + 半衰期遗忘 + 有效间隔复习）** | **0.1306** | 0.1774 | 87.8% | **0.381** | **0.0819** | **+0.0007** |

- 长间隔事件（同一单元两次作答间隔 ≥7 天）402 次；Ours 在作答前对衰减后掌握度的长间隔 MAE 为 0.0819，较纯 BKT 降低约 53%，预测偏差仅 +0.0007；
- Ours 在追踪 MAE（0.1306）最低、掌握判定 F1（0.381）最高；RMSE（0.1774）略高于累计平均（0.1720），掌握判定准确率（87.8%）低于累计平均（90.1%），说明并非所有指标都最优，但长间隔校准与状态区分能力更适合驱动复习与诊断；
- 低→高冲突确认后的最终掌握度均值约 0.315，仅表示“确认掌握状态发生正向变化”，不代表学生已经掌握。

**冲突检测与生命周期**（4 种情形 × 30 条 = 120 条脚本化序列）：

| 指标 | 结果 |
|---|---|
| 矛盾检出率（第 3 次作答即触发冲突） | 100% |
| 高→低 二次失败后确认低掌握（冲突关闭且掌握度 <0.40） | 100% |
| 冲突期再次答对 → 判定误报并恢复高掌握（>0.60） | 100% |
| 低→高 二次答对后确认新状态（冲突关闭且掌握度显著上升） | 100% |
| 低可信证据不触发冲突（特异性） | 100% |
| 声明版本连续 + 唯一生效声明 + 事件审计一致比例 | 100% |

> 以上为固定随机种子下的合成数据评测，用于验证机制与消融差异，不代表真实教学效果。

### 5.4 真实 LLM 与真实教材验证（第二轮）

接入 DeepSeek 官方 API（`deepseek-chat`，OpenAI 兼容，Key 仅通过环境变量注入），用 3 份公开许可的真实英文教材章节（OpenStax 经济学 Ch1-2、心理学 Ch1；LibreTexts/Curtis&Irvine 微观经济学 Ch1-2；语料见 `backend/eval_materials/`）运行 `backend/run_llm_validation.py`，最终轮 **71 次调用 / 71 成功 / 0 失败**（256.7 秒）：

| 项目 | 结果 |
|---|---|
| 未知真实教材建课（经济学，85,672 字符） | 7/7 抽取批成功；7 个学习单元与教材 1.1–1.4、2.1–2.3 一致且顺序正确；14 任务、70 节点/108 边、覆盖率 100%、330/600 分钟；**跨小节先修关系未观察到**，7/129 关系端点未对齐 |
| 两本真实教材融合（OpenStax + LibreTexts） | 15 个单元（7+8）各自保留；136 个输入实体 → 124 节点，跨教材合并节点 10 个（Economics、Scarcity、Specialization、Microeconomics、Macroeconomics、Theory、Model、Mixed Economy、机会成本、PPF），均保留两本表述、无同名重复；LLM 判别合并 6、拒绝 8 |
| 跨学科真实教材（心理学，63,252 字符） | 4 个单元与 1.1–1.4 一致；4 任务、81 节点/127 边；无学科专属规则 |
| 教学六环节 | 材料 `generated_by=llm`、出题 `mode=llm`（数值题通过质量门控）、主观题 `rubric_llm`、问答 `mode=llm`（英文提问带 4 条引用；中文问英文教材检索失败但如实拒答） |
| 规则评分 vs LLM 评分 | 「关键词丰富但概念错误」回答：规则 0.7867/correct，LLM 0.32/incorrect；较完整但未充分展开回答：规则 0.7867/correct、LLM 0.545/partial（提交后任务保持 in_progress，掌握度 0.30→0.3285） |
| 困难对齐基准（10 对，自建） | 规则基线准确率 0.4（2 个同名异义误合并、4 个同义/跨语言漏合并）；严格化 LLM 判别 10/10（P=R=F1=1.0）；早期宽松 prompt 下 LLM 全部判 equivalent（0.4） |
| 个性化对照（离线确定性，`run_personalization_check.py`） | 同一目标/教材：薄弱型 A → 下一步「针对性补救 · 时间复杂度（概念理解）」、根因「线性表」；进阶型 B → 「引入新知识 · 哈希表（概念理解）」、无先修缺口；动作/任务/根因/材料动作均不同 |

**局限**：真实教材先修关系推断弱、关系端点 2.9%–5.4% 未对齐、输出语言不稳定、对齐基准规模小且非独立盲测、跨语言检索缺失、规则与 LLM 评分各有偏差、未验证真实学习效果。详细数据、人工抽查与复现方式见 [`docs/LLM真实验证报告.md`](docs/LLM真实验证报告.md) 与 [`docs/llm_validation_results.json`](docs/llm_validation_results.json)。

---

## 6. 测试

```powershell
python -X utf8 -m pytest backend/tests -q
# 55 passed
```

覆盖：文档解析与切分（含真实教材长编号标题）、通用实体抽取、对齐融合（别名/多表述/来源/单元-细节粒度保护）、先修闭包与拓扑、课程编译与重编排（含非法深度/预算校验）、**题目生成与质量门控（联系型选择题、干扰项错因标签、公开视图脱敏、LLM 出题拒绝旧模板/无标签/照抄单元描述）**、各类评分器（客观题错因反馈、填空、数值、开放题规则/覆盖度）、BKT/遗忘/冲突/声明/迁移、有效复习计数、低→高证据阈值、修正来源置信度、同名异义迁移保护、事件链重放、调度器（含无对应任务冲突状态跳过、已通过未掌握优先巩固、学习阶段语义）、多跳根因诊断、课堂完整作答链路、问答、全部 API 端点、演示数据与级联删除（含上传文件清理与数据库一致性）。

此外还执行了**独立临时数据库 + 独立服务进程**的全链路 API 检验（**165 项断言全部通过**）：MD/TXT/PDF/DOCX 四类上传、图谱对齐与来源可追溯、课程编译与重编排、复习/诊断/三条冲突路径（低→高确认、高→低误报、高→低确认）、已通过未掌握巩固、**应用层级练习题评分（优先情境/误区型选择题确定性判分；无可用知识点兜底开放题时走评分细则，开放题规则评分另由 pytest 覆盖）**、问答、人工修正/遗忘、跨课程迁移、演示种子优先级、删除级联、多跳根因诊断（K 组 10 项）、事件链重放（J15），以及数据库级一致性审计。同时在真实浏览器（Edge）中完成六页面交互走查，并对新增的先修根因诊断卡片、学习阶段徽章与巩固推荐做了增量巡检；V2.4 后端出题与评分改动经样例课程多层级出题抽查（栈/查找/时间复杂度/队列等）与 pytest/full_check 验证。

**真实 LLM 与真实教材验证（DeepSeek deepseek-chat）**：使用 3 份公开许可的真实教材章节（OpenStax 经济学 Ch1-2、心理学 Ch1；LibreTexts 微观经济学 Ch1-2）完成未知教材自主建课、两本真实教材融合、跨学科教材、教学六环节实测与 10 对困难对齐基准；最终轮 71 次真实调用 0 失败；详见 [`docs/LLM真实验证报告.md`](docs/LLM真实验证报告.md) 与 [`docs/llm_validation_results.json`](docs/llm_validation_results.json)。

---

## 7. 已知限制与后续工作

- **原型存储**：SQLite + JSON 字段；向量检索为轻量词法/哈希实现。生产环境建议 PostgreSQL + pgvector、Neo4j（或 AGE）存图谱、Redis 缓存在线资产，并把同步编排迁移为后台任务队列。
- **LLM 已实测但仍有限**：DeepSeek `deepseek-chat` 已实测六个调用环节与 3 份真实教材章节，但真实教材上**先修关系自动推断弱**、关系端点少量未对齐、输出语言不稳定；对齐基准仅 10 对自建样本；未做多模型对比、成本/延迟统计与大样本独立评测。配置 Key 后启用，失败自动回退离线规则。
- **抽取规则**：离线抽取对结构化 Markdown/教材排版效果最好；真实英文教材的细粒度抽取依赖 LLM（离线规则在其上仅能识别章节标题）；扫描版 PDF 或自由版式仍需 OCR 与版面分析。
- **主观题评分**：离线 `rubric_keyword` 依赖关键词，对「关键词丰富但概念错误」的回答会偏高（实测 0.7867/correct）；LLM `rubric_llm` 能识别概念错误但可能偏严。两者均需校准、多评分器融合与 `requires_review` 人工复核；代码题尚无执行沙箱。
- **原文阅读与按需精讲（V2.3）**：原文段落按 `source_refs` 关联的 chunk 取出，多本教材用来源 Tab 切换而非逐段对齐；少数旧数据无 chunk_id 时回退到章节匹配/抽取引文；PDF/复杂版式原文段落切分可能不理想；离线「AI 精讲」实为明确标注的结构化导读，依赖术语在原文中出现；LLM 按需精讲仅做两次真实探针，未覆盖全部单元与模式。
- **离线出题（V2.4）**：离线选择题以图谱中的条件/误区/示例/先修关系为素材，但题干仍会点名单元，本质是「给关系选判断」的通用启发式，不是完整情境推理；`_MUTATION_PAIRS` 可反转的通用限定词有限，部分干扰项仍偏明显；无自动数值/代码计算题；LLM 出题的新提示词与门控仅用 FakeLLM 单测验证，未重新跑真实 LLM 出题探针，也未按学生水平做题目难度校准。
- **跨语言检索与问答**：中文提问检索英文教材片段会失败（LLM 仍如实拒答、无幻觉），需多语言句向量或查询改写。
- **学习效果验证**：消融评测为合成数据；真实教材验证为小规模人工审查与机制测试；真实教学效果需在课程中开展前后测与对照实验。
- **账号体系仍为课程原型级**：已有注册/登录/退出、PBKDF2 密码哈希、可撤销会话与数据隔离，但尚无邮箱验证、找回密码、第三方登录、角色权限与登录限流；生产环境需补齐。

---

## 8. 参考工作

- A-MEM: Agentic Memory for LLM Agents（Xu et al., 2025）— 记忆笔记与动态链接演化
- HippoRAG: Neurobiologically Inspired Long-Term Memory for LLMs（Gutiérrez et al., 2024）— 知识图谱 + Personalized PageRank 检索
- Graphiti / Zep: Temporal Knowledge Graph Architecture for Agent Memory（Rasmussen et al., 2024）— 时序知识图谱、冲突消解与情节记忆
- Mem0: Building Production-Ready AI Agents with Scalable Long-Term Memory（Chhikara et al., 2025）
- LightRAG: Simple and Fast Retrieval-Augmented Generation（Guo et al., 2024）— 图结构双层检索
- Knowledge Tracing 与 Bayesian Knowledge Tracing 相关工作；间隔重复与遗忘曲线（Ebbinghaus / FSRS 思路）
- 选题六说明：知识图谱与长期记忆驱动的个性化教学智能体（郑州大学卓越工程师学院）
