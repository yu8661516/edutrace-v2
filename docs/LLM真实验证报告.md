# EduTrace V2 真实 LLM 与真实教材验证报告

| 项目 | 内容 |
|---|---|
| 验证日期 | 2026-12-25 ~ 2026-12-26 |
| 验证模型 | DeepSeek 官方 API：`deepseek-chat`（OpenAI 兼容 `/chat/completions`，`base_url=https://api.deepseek.com`） |
| 验证脚本 | `backend/run_llm_validation.py`（真实教材/融合/教学/困难对齐）；`backend/run_personalization_check.py`（个性化对照） |
| 原始结果 | `docs/llm_validation_results.json`、`docs/personalization_check_results.json` |
| 真实语料 | `backend/eval_materials/`：OpenStax Principles of Economics 2e Ch1-2、OpenStax Psychology 2e Ch1、LibreTexts Principles of Microeconomics (Curtis & Irvine) Ch1-2（公开许可，见语料 README） |
| 调用统计 | 最终一轮 **71 次调用 / 71 次成功 / 0 次失败**，总耗时 **256.7 秒**（不含此前多轮调试与探测调用；全部调用均为真实 HTTP 请求，无 mock） |
| 密钥安全 | API Key 仅通过进程环境变量注入，不写入代码、配置、日志、数据库或文档 |

---

## 1. 摘要与总体结论

本轮针对上一轮评估指出的核心短板（「大模型未真实参与」「未验证真实教材」「对齐只在简单样例上」），接入真实 DeepSeek 模型完成了三项验收场景与一项算法基准：

| 验证项 | 结论 | 关键证据 |
|---|---|---|
| **场景 A：未知真实教材自主建课** | **基本通过（有明确改进项）** | OpenStax《Principles of Economics 2e》Ch1-2（85,672 字符连续英文论述）→ LLM 7/7 批成功抽取，生成 **7 个学习单元**（与教材 1.1–1.4、2.1–2.3 七个编号小节完全一致、顺序一致）、14 个 apply 层任务、70 节点/108 边、覆盖率 100%、预算可行；但跨单元**先修关系推断不足**（关系以 part_of/related_to 为主）、132 条关系中 7 条端点未对齐 |
| **场景 B：多教材融合** | **基本通过（有改进项）** | OpenStax 经济学 + LibreTexts Curtis&Irvine 微观经济学（两本不同来源真实教材）→ 15 个单元（7+8 各自保持教材结构）、136 个输入实体合并为 124 个节点，跨教材合并节点 **10 个**（Economics、Scarcity、Specialization、Microeconomics、Macroeconomics、Theory、Model、Mixed Economy、机会成本/opportunity cost、PPF/production possibilities frontier），均保留两本教材各自表述且无同名重复节点；LLM 判别合并 6 次、拒绝 8 次 |
| **场景 C：跨学科真实教材** | **通过** | OpenStax《Psychology 2e》Ch1（63,252 字符）→ 4 个单元与 1.1–1.4 完全一致，81 节点/127 边，零硬编码心理学知识；证明通用抽取/本体/编排可跨学科工作 |
| **教学闭环六环节** | **通过** | 抽取、融合语义判别、材料生成（`generated_by=llm`）、题目生成（`mode=llm`，本轮生成一道数值计算题并通过质量门控）、主观题 LLM 评分（`rubric_llm` vs 规则 `rubric_keyword`）、课程问答（`mode=llm` 带 `[资料n]` 引用）全部实测成功 |
| **困难对齐基准（10 对）** | **通过（小样本）** | 规则基线 4/10 正确（准确率 0.4，2 个同名异义误合并、4 个同义异名/跨语言同义漏合并）；严格化 LLM 判别 **10/10**（P=R=F1=1.0） |
| **个性化教学对照** | **通过（机制层面）** | 同一目标「掌握哈希表并能应用」：薄弱型 A 下一步「针对性补救 · 时间复杂度（概念理解）」、诊断根因「线性表（低掌握）」；进阶型 B 下一步「引入新知识 · 哈希表（概念理解）」、诊断「无先修缺口」；推荐材料动作/任务均不同 |

**总体判断**：接入真实 LLM 后，系统在真实、未预处理教材上能够完成「解析 → 单元/细节抽取 → 融合 → 编排 → 教学」的端到端流程，且能识别跨教材同义概念与同名异义；**但当前仍不能宣称高精度通用知识融合/先修推断**：先修关系稀疏、部分关系端点未对齐、LLM 输出的描述语言不稳定、缺乏独立金标准与更大规模样本，详见第 9 节。本轮同时修复了真实调用中暴露的 10 余个工程与算法缺陷（见 `docs/测试报告.md` 第二轮缺陷表）。

---

## 2. 验证环境与真实教材语料

### 2.1 运行方式

- 脚本在导入 `edutrace` 前设置独立临时数据目录 `EDUTRACE_DATA_DIR`，不污染演示库；
- 环境变量：`EDUTRACE_LLM_API_KEY`（用户提供的 DeepSeek Key，仅存在于运行进程环境）、`EDUTRACE_LLM_BASE_URL=https://api.deepseek.com`、`EDUTRACE_LLM_MODEL=deepseek-chat`、`EDUTRACE_LLM_TIMEOUT=90`、`EDUTRACE_LLM_PROVIDER=auto`；
- `LLMClient` 记录 `calls/successes/failures/last_error`，每一项验证同时记录文档级 `extraction_stats`（LLM 批次数/失败批次数/补齐单元数）与融合级 `llm_calls/llm_merges/llm_rejects/llm_alias_checks`；
- 真实教材如果存在编号章节标题，抽取后执行**章节标题约束**：仅标题匹配的单元保留为学习单元，LLM 额外标出的专栏/子标题降级为细节归入最近主单元，遗漏标题由系统补齐并按教材顺序排序（该约束由本轮验证发现并加入）。

### 2.2 真实教材语料

| 键 | 文件 | 来源与版本 | 章节 | 字符数 | 许可 |
|---|---|---|---|---|---|
| econ | `openstax_principles-economics-2e_ch1-2.txt` | OpenStax, Principles of Economics 2e | Chapter 1–2（1.1–1.4、2.1–2.3 共 7 小节） | 85,672 | CC BY 4.0 |
| psych | `openstax_psychology-2e_ch1.txt` | OpenStax, Psychology 2e | Chapter 1（1.1–1.4 共 4 小节） | 63,252 | CC BY 4.0 |
| micro_curtis | `libretexts_curtis-irvine_micro_ch1-2.txt` | LibreTexts / Lyryx, Principles of Microeconomics (Curtis and Irvine) | Chapter 1–2（1.1–1.5、2.1–2.3 共 8 小节） | 62,680 | CC BY-NC-SA 4.0 |

语料说明：三份文本均为**真实公开教材章节的连续英文论述**（正文为段落、案例框、图表说明等），抓取时只移除了网页导航/样式与图片，**没有**添加「定义：」「核心概念：」「先修知识：」等结构化标记，也没有预置题库或人工知识图谱。抓取脚本：`backend/fetch_openstax.py`、`backend/fetch_libretexts.py`；来源 URL、页码/章节元数据见 `backend/eval_materials/*.meta.json` 与 `README.md`。`docs/llm_validation_results.json` 中 `materials.*.chars` 记录的是文件字节数（含 CRLF 换行），上表字符数为以 UTF-8 读取并统一换行后的文本长度（`len(text)`）。

---

## 3. 场景 A：未知真实教材自主建课（OpenStax 经济学 Ch1-2）

**输入**：`econ` 文本（85,672 字符，7 个编号小节），以 3 本样例教材式的普通上传方式构建课程，目标「系统掌握稀缺性、机会成本、生产可能性边界与专业化分工」，深度 `apply`，预算 600 分钟，无聚焦知识点（全课程）。

### 3.1 结果指标

| 指标 | 实测值 | 说明 |
|---|---|---|
| 状态 / 耗时 | `ready` / 56.1 秒 | 11 次 LLM 调用（7 个抽取批次 + 4 次融合判别），0 失败 |
| 抽取统计 | 7/7 批成功，0 失败批，补齐单元 0 | `extraction_mode=llm` |
| 学习单元 | **7 个**：1.1 What Is Economics… / 1.2 Microeconomics and Macroeconomics / 1.3 How Economists Use Theories and Models… / 1.4 How To Organize Economies… / 2.1 How Individuals Make Choices Based on Their Budget Constraint / 2.2 The Production Possibilities Frontier and Social Choices / 2.3 Confronting Objections… | 与教材 7 个编号小节一一对应，顺序从 1.1 到 2.3（此前缺少长标题 2.1 的问题已修复） |
| 教学任务 | 14 个（每单元 understand + apply） | 全部单元成为目标（无聚焦），覆盖率 100%、先修违规 0、预算 330/600 分钟（可行） |
| 实体与关系 | 输入 70 实体 → 70 节点；输入 129 关系 → 新增 108、合并 14、未对齐 7 | `merged_nodes_total=0`（本教材内部无同名/别名合并），`llm_calls=4`（4 次判别均拒绝合并），描述以中文概括为主 |
| 来源 | 每个实体附带 `quote` 与页码（按原文定位）；单元 `source_count` 6–15 处 | 来源引文可追溯；题录/来源正确性仅做抽样人工核查（见 3.2） |
| 任务/图谱规模 | 70 节点 / 108 边 | 对比内置结构化语料：规则抽取在本类真实文本上仅能拿到章节标题，无法抽取 70 个细粒度实体 |

### 3.2 人工抽查（示例）

- **单元 2.1** 生成了预算约束材料（由教学引擎基于单元与来源）：正确指出「预算约束描述在给定价格和收入下消费者能负担的组合，Alphonso 例：每周 $10、汉堡 $2、车票 $0.5，多买一个汉堡少买 4 张车票；预算约束线斜率为负；线上点花完收入、线内点有剩余、线外不可负担」；并给出了适用于消费者的预算约束与适用于生产者的 PPF 的区别。
- **知识要点**：如「预算约束线表示在给定收入和价格下，消费者能负担的所有商品组合」「斜率为负，反映两种商品的权衡关系」「线上点表示收入全部花完，线内点有剩余，线外不可负担」，均与 OpenStax 原文一致，引用来源 4 条（全部来自 2.1 小节与 1.1 小节）。
- **抽取实体示例**：`Scarcity`、`Opportunity cost`、`Budget constraint`、`Production possibilities frontier`、`Division of labor`、`Specialization`、`Sunk cost` 等（中文描述概括原文；实体名保留英文或中文概括）。

### 3.3 暴露的问题

1. **先修关系推断不足（最重要）**：模型给出的关系以 `part_of`、`related_to`、`contrasts_with` 为主，**未观察到跨小节的 `prerequisite` 关系**；因此 14 个任务的先修依赖主要来自课程编译器的同单元层级依赖，跨单元拓扑顺序实际上退化为教材章节顺序，`prerequisite_coverage=1.0` 是因没有先修约束可违反。真实教材上「先修知识自动推断」尚不成立，需要专门的关系抽取/验证策略。
2. **关系端点未对齐**：129 条输入关系中 7 条（5.4%）的 source/target 名称在节点中找不到对应（`unresolved_relations`），多为 LLM 在关系里使用了与实体略不同的名称（如单复数/大小写/中文名）。
3. **描述语言**：prompt 要求「用原文语言概括」，但 DeepSeek 仍倾向输出中文概括（对中文界面可接受，但严格意义上与「保持原文语言」不一致）；示例引文 `quote` 仍为原文。
4. **实体粒度**：70 个实体中约一半为术语/人物/著作/案例，如 `Principles of Physiological Psychology`、`Volkerpsychologie` 等（心理学章节里出现的人物与书名）——对通识导论型教材是合理的细粒度知识，但部分更接近「名词解释」而不是可教学概念；`node_type` 多被归为 `Concept`，类型区分度一般。
5. **任务时长**：单元估计时长 20–55 分钟来自 `12 + 3×细节点数 + 4×(难度−1)` 启发式，与真实学习时间无直接校准。

---

## 4. 场景 B：两本不同来源真实教材的融合（经济学）

**输入**：`econ`（OpenStax，85,672 字符，7 小节）+ `micro_curtis`（LibreTexts Curtis&Irvine，62,680 字符，8 小节），同一课程、深度 apply、预算 900 分钟、无聚焦。

### 4.1 结果指标

| 指标 | 实测值 | 说明 |
|---|---|---|
| 状态 / 耗时 | `ready` / 107.1 秒 | 29 次 LLM 调用（15 个抽取批次 + 14 次融合判别），0 失败 |
| 抽取统计 | 文档 1：7/7 批，补齐 1 单元；文档 2：8/8 批，补齐 0 | 两本教材均 `extraction_mode=llm` |
| 学习单元 | **15 个**：OpenStax 7 个（1.1–1.4、2.1–2.3）+ LibreTexts 8 个（What's it all about? / Understanding through the use of models / Opportunity cost and the market / A model of exchange and specialization / Economy-wide production possibilities / Data analysis / Data, theory and economic models / Ethics, efficiency and beliefs） | 两本教材各自章节结构完整保留；单元按教材出现顺序排列 |
| 实体融合 | 输入 136 实体（68 + 68）→ **124 节点**；合并 12 次（文档 1 内部 2 次、文档 2 内部 10 次，其中**跨教材合并节点 10 个**）；别名合并 2 次 | 无同名重复节点（duplicate name nodes = 0） |
| 关系 | 输入 245 条 → 新增 209、合并 29、未对齐 7（文档1 6 + 文档2 1） | 两本教材对同一关系的证据合并保存在 `evidence` 中 |
| LLM 融合判别 | `llm_calls=14`：合并 6、拒绝 8；别名精确命中核验 3 次 | 相比未加粒度保护的早期轮次，单元与细节不再错误互并 |
| 编排 | 30 个任务（15 单元 × 2 层），计划 605/900 分钟，覆盖率 100%、先修违规 0、可行 | 无告警、无裁剪 |

### 4.2 跨教材合并节点（人工核查，共 10 个）

| 合并节点 | 纳入教材 | 保留表述数 | 备注 |
|---|---|---|---|
| Economics | OpenStax + LibreTexts | 2 | 两本教材对经济学的定义；早期曾因同名核验过严被分开，本版本正确合并 |
| Scarcity | 两本 | 2 | 稀缺性定义互补 |
| Specialization | 两本 | 2 | 另一本为 `specialize` 词形与专业化示例，合并合理 |
| Microeconomics | 两本 | 2 | 同名概念，保留两本定义 |
| Macroeconomics | 两本 | 2 | 同名概念，保留两本定义 |
| Theory | 两本 | 2 | 科学理论/模型语境下的定义（两本均指对现象的系统解释），合并可接受 |
| Model | 两本 | 2 | 经济模型定义，合并合理 |
| Mixed Economy | 两本 | 2 | 混合经济，`混合经济` 作为别名 |
| 机会成本 / opportunity cost | 两本 | 3 | 两本教材的 `opportunity cost`（含 `Opportunity cost`、`Opportunity costs`）合并为一个细粒度实体，保留 3 份表述 |
| production possibilities frontier | 两本 | 2 | 含 `PPF`、`Production possibility frontier (PPF)` 等别名，概念等价合并合理 |

**人工评价**：10 个跨教材合并节点全部符合同一知识身份；没有出现将不同概念错误合并的情况；同一本教材内部的重复抽取（如两个词形）也被合并。两本教材对同一概念的不同表述全部保留在 `meta.expressions` 中（例如 Economics、Scarcity、机会成本均含 2–3 份不同来源的表述），课程未因第二本教材的加入产生重复单元或重复任务。

### 4.3 暴露的问题

1. **关系端点未对齐 7/245（2.9%）**；**关系类型仍缺跨教材先修**（两本教材的小节之间没有 prerequisite 关系，课程先修依赖仍只有同单元层级）。
2. **同名/近义概念合并仍保守**：由于开启了同名异义核验与严格 LLM 判别，部分本可合并的概念在某些轮次被保留为两个同名节点（本轮最终运行 duplicate=0，但早期轮次出现过 `Specialization`、`Theory` 被 LLM 判为 distinct 的情况），说明阈值与提示存在波动。
3. **合并单元的命名**：在加入「单元/细节粒度保护」前，LibreTexts 的小节 `Opportunity cost and the market` 曾与 OpenStax 的细节节点「机会成本」合并并被提升成名为「机会成本」的学习单元；本轮已修复（学习单元只与学习单元合并），15 个单元名称均与教材标题一致。此问题说明粒度与身份对齐需要在更大数据上继续验证。
4. **重复度与教材定位重叠**：两本教材都是入门经济学，重复概念多；对「一本基础 + 一本进阶」的融合未测试；跨教材表述的冲突（如适用条件不同）在数据中不强，没有触发冲突保留机制。

---

## 5. 场景 C：跨学科真实教材（OpenStax 心理学 Ch1）

**输入**：`psych`（63,252 字符，4 个编号小节），目标「理解心理学的研究对象、历史流派与科学方法」，深度 understand，预算 300 分钟。

| 指标 | 实测值 | 说明 |
|---|---|---|
| 状态 / 耗时 | `ready` / 55.1 秒 | 14 次 LLM 调用（4 抽取批 + 10 融合判别），0 失败 |
| 抽取 | 4/4 批成功，0 补齐 | 单元 4 个：What Is Psychology? / History of Psychology / Contemporary Psychology / Careers in Psychology（与 1.1–1.4 一一对应） |
| 实体与关系 | 81 节点 / 127 边；输入 81 实体、153 关系；关系合并 26，未对齐 0 | `merged_nodes=0`，LLM 融合判别 10 次均拒绝（无合并需求） |
| 编排 | 4 任务（每单元 understand），计划 210/300 分钟，覆盖率 100%、可行、0 告警 | 全部 4 个单元成为核心目标 |
| 抽取实体示例 | `Wilhelm Wundt`、`Structuralism`、`Functionalism`、`Introspection`、`Natural selection`、`Critical thinking`、`Scientific method`、`Hypothesis`、`Theory` 等 | 无需任何心理学专属规则，证明通用本体与编排跨学科有效 |

**人工评价**：跨学科真实文本可被完整建课，单元划分准确、细粒度实体符合教材概念层级，所有单元有充分来源（10–16 条），任务数合理。**问题**：同样缺乏跨小节 prerequisite；81 个实体中约 60 个为人物、著作、流派等陈述性细节，对「理解/应用」类教学任务需要教师审核学习目标与题目质量；心理学的 `Careers in Psychology` 节（职业介绍）也被当成学习单元（规则上合理，但教学价值有限，说明需要课程目标/价值筛选而非仅按标题建单元）。

---

## 6. 教学闭环的真实 LLM 实测

以场景 A 创建的课程为对象（学习者 #1，目标单元为 **2.1 How Individuals Make Choices Based on Their Budget Constraint** 的应用层级任务），实测材料、出题、评分、问答四个教学环节（共 7 次 LLM 调用，0 失败）：

### 6.1 学习材料（`serve_material(action="EXPLAIN", llm=真实)`）

- `generated_by = "llm"`，`llm_generated = true`；
- 输出节选（中文，约 500 字）：解释预算约束「在给定商品价格和消费者收入下，消费者能够负担的两种商品的组合……Alphonso 每周 $10、汉堡 $2、车票 $0.5……预算约束线为直线，斜率为负，表示多买一个汉堡必须放弃 4 张车票；适用条件：收入固定、价格固定、只有两种商品」；
- `key_points`（3 条）：预算约束线表示所有可负担组合；公式 `Budget = P1×Q1 + P2×Q2`；斜率 `-P1/P2` 反映相对价格；
- 引用了 4 条来源（教材 2.1 小节）；相比离线模板的固定措辞，LLM 材料更具体、有例子、有适用条件说明。

### 6.2 出题（`create_question(llm=真实)`）

- 返回 **数值计算题**（`question_type=numeric`，`evaluator_type=numeric`，`mode=llm`，`quality.passed=true`，`requires_review=false`）；
- 题干：「某消费者每周用于购买咖啡和面包的预算为 60 元。咖啡每杯 6 元，面包每个 4 元。若他本周购买 6 杯咖啡，那么他最多还能购买多少个面包？」（参考答案 6 个，由 LLM 生成、质量门控通过；确定性数值评分器可直接评分）；
- 说明：LLM 题目生成会自动选择题型（本轮为 numeric），并走对应评价器；题目质量门控通过。
- 另外对同一任务构造的确定性简答题用于 6.3 的对比（`generate_assessment(llm=None)`）。

### 6.3 主观题评分：规则 vs LLM（同一题目、同一回答）

主观题题目：请结合一个具体例子或问题情境，说明如何运用「How Individuals Make Choices Based on Their Budget Constraint」解决问题，并写出关键步骤或理由。

| 回答 | 规则评分 `rubric_keyword` | LLM 评分 `rubric_llm` |
|---|---|---|
| **关键词丰富但概念错误**（「预算约束就是做选择时实际花掉的钱，比如买咖啡花 30 元，机会成本就是这 30 元」） | **0.7867 / correct**（且 `requires_review=false`：因为关键词/词项覆盖度足够，规则评分无法识别概念错误） | **0.32 / incorrect**；反馈指出：「预算约束是有限收入在不同商品/用途间的分配与权衡，而非实际支出或机会成本；未说明预算约束方程、斜率或权衡关系，例子未体现两种商品在收入与价格约束下的选择」 |
| **较完整的回答**（机会成本定义准确并举例，但重点偏机会成本、未充分展开预算约束公式） | **0.7867 / correct**（与错误回答得分相同，无法区分质量） | **0.545 / partial**；反馈指出：机会成本解释正确、例子具体，但未准确阐述预算约束的可负担组合、价格与收入约束、方程/斜率，属于偏题式举例 |

- **结论**：规则评分对「关键词丰富但概念错误」的回答给出了及格/正确（0.7867），存在明显误判风险；LLM 评分能区分概念错误（0.32 incorrect）与部分正确（0.545 partial），但也更严格（对「较完整回答」仍判 partial，且可能对「另一种正确解法」偏严）。两者各有偏差，说明**规则评分不可单独作为掌握依据**，LLM 评分也需要校准、rubric 明确化与人工复核机制。
- **通过正式 `submit_answer(..., llm=真实)` 提交较完整回答**：`grading_method=rubric_llm`、`score=0.545`、`result=partial`、`evidence_strength=0.60`、`grading_confidence=0.78`、`requires_review=false`；任务保持 `in_progress`（未误判通过）；长期记忆 `updated`：掌握度 0.30 → 0.3285、置信度 0 → 0.129（低可靠性证据仅小幅更新，符合设计）。

### 6.4 课程问答（`answer_question(llm=真实)`）

| 查询语言 | 检索结果 | 回答 |
|---|---|---|
| 与教材一致的英文问题：「What is opportunity cost, and how does it differ from sunk cost?」 | 检索到 4 条教材片段（2.1 预算约束小节 3 条 + 1.1 小节 1 条） | `mode=llm`；用中文给出机会成本（引 Alphonso 汉堡/公交车票例，[资料2]）与沉没成本（Selena 电影票例，[资料1]）的定义、区别，并在句末标注 `[资料n]`；有引文支撑，无编造 |
| 中文问题：「什么是机会成本？它与沉没成本有什么区别？」 | 检索未命中英文正文（词法/哈希向量无法跨语言匹配，只选到标题/版权信息片段） | `mode=llm`；模型明确回答「根据现有课程资料，无法回答……不应编造」，并建议提供相关章节正文；**没有幻觉**，但暴露跨语言检索短板 |

### 6.5 六个 LLM 环节实测汇总

| 环节 | 代码位置 | 本轮结果 | 回退/失败情况 |
|---|---|---|---|
| 知识抽取 | `ingestion/extractor.py::_extract_llm` | 三份教材共 19 批（7+8+4）全部成功、0 失败批；`extraction_mode=llm` | 此前轮次曾出现 1 个批次 JSON 解析失败 → 该批跳过、由章节约束补齐单元，整体未失败（回退机制有效）；最终轮 0 失败 |
| 实体语义对齐 | `knowledge/fusion.py::_llm_judge_merge` | 三份真实教材 + 融合共 28 次融合判别（4+14+10）：合并 6、拒绝 22；`llm_alias_checks` 3 次；10 对困难基准 10/10 | 判别失败时回退规则（仅别名精确/高分合并）；未观察到异常（0 调用失败） |
| 学习材料生成 | `tutoring/teaching.py::_llm_material` | `generated_by=llm`，内容包含定义、例子、公式、适用条件与要点（本轮为 V1 提示词）；**V2.1 升级后另做单次探针**：`material_version=v2`，概念精讲 916 字/5 段、6 要点、3 误区、4 引用 | 结果不符合 JSON 字段校验时回退离线模板（本轮未触发）；V2.1 增加质量底线：`explanation < 150` 字或 `key_points < 2` 即回退离线结构化讲义 |
| 题目生成 | `assessment/generator.py::_try_llm_question` | `mode=llm`，`numeric` 题，质量门控通过（该次为 V2.3 及以前提示词；V2.4 新提示词与门控未重跑真实 LLM 探针，见下方更新说明） | 校验失败回退确定性模板（本轮未触发；V2.4 新增拒绝旧模板/照抄描述/缺标签干扰项） |
| 主观题评分 | `assessment/evaluators.py::_eval_rubric_llm` | `grading_method=rubric_llm`，区分错误回答与部分正确回答 | 细则缺失/返回不完整时回退 `rubric_keyword`（本轮未触发） |
| 课程问答 | `tutoring/qa.py::_llm_answer` | 英文问题 `mode=llm`、引用 4 条；中文问题如实拒答 | 模型失败/空回答回退抽取式回答（本轮未触发） |

**调用/失败统计（最终轮）**：`calls=71, successes=71, failures=0, last_error=null`；场景 A 11 + 教学 7 + 场景 B 29 + 场景 C 14 + 困难基准 10 = 71。整个验证过程跨越 6+ 次完整运行与若干探针（累计 400+ 次真实调用），所有网络/JSON/字段异常均被回退或批级容错处理，无一次导致课程构建失败。

> **V2.1/V2.2 更新说明（学习材料重构与叙述修订）**：针对「学习材料内容混杂、概念精讲只有寥寥数语」的反馈，`_llm_material` 提示词与结构已升级为 3–5 段、500–900 字并输出 `definition / explanation / key_points / example / misconceptions / check_question`，不达质量底线自动回退离线六节结构化讲义。**V2.2 进一步要求 `explanation` 写成一节能顺着读下去的连贯讲义**：第一段用自己的话点明含义与问题，中间段按「为什么需要 → 核心思想/关键概念如何配合 → 具体怎么做/性质」自然推进并用过渡句承接，最后落到适用条件、边界或先修联系；明确禁止「下面从…展开」「这些概念从不同侧面…」等套话、禁止用分号硬拼要点、禁止逐条复述会单独成节的「关键要点/示例/常见误区」。新增的单次真实探针（DeepSeek `deepseek-chat`，独立临时目录，共 4 次调用 0 失败）在「单调栈」单元得到 `generated_by=llm`、916 字/5 段概念精讲、6 条要点、3 条误区、含步骤示例与 4 条教材引用；该探针使用 V2.1 提示词、未纳入上表 71 次统计，**V2.2 连贯性提示词与完整 `run_llm_validation.py`（71 次）尚未重新执行**；离线 V2.2 叙述已通过 pytest 禁用套话断言、全链路 L1/L2、浏览器与截图验证。
>
> **V2.3 更新说明（原文优先 + 按需精讲）**：学习流程改为默认展示教材原文全文（不调用 LLM），用户点击后再调用 `explain_reading`（提示词要求只用原文与单元知识、只解释不替代原文、输出 2–4 个连贯短段 150–400 字 + 一句话 takeaway）。独立临时库真实探针（DeepSeek `deepseek-chat`）：对「栈」原文第 2 段生成 `simple`（255 字 / 3 段）与 `contrast`（305 字 / 3 段）均成功，`explained_by=llm`，含 takeaway 与参考原文；探针共 5 次调用 0 失败（建课 3 次 + 精讲 2 次），未纳入原 71 次统计，完整 71 次回归与多单元/多模式系统评测尚未重跑。
>
> **V2.4 更新说明（图谱联系型练习与错因反馈）**：`_try_llm_question` 提示词与校验已升级：`single_choice` 要求 4 个互不相同选项、3 个错误干扰项逐个带合法 `error_type`（`misconception/wrong_condition/concept_confusion/irrelevant`），拒绝旧「下列关于 X 的描述，哪一项最准确」模板、照抄本单元/其它单元描述原句、正确答案原句泄露进题干、选项重复/空/非 4 项；任一不通过自动回退离线联系型题。V2.4 **未重新执行真实 LLM 出题探针**，上述门控仅由 FakeLLM 单元测试验证（合法情境题保留并重排 A–D、缺标签/照抄其它单元描述被拒绝并回退）；离线出题、错因标签与评分反馈不依赖 LLM。本节 71 次真实调用结果与探针记录保持原样，未纳入 V2.4 的虚拟/离线测试。

---

## 7. 困难实体对齐基准（规则基线 vs LLM 判别）

10 对人工构造的困难样本（4 对同义异名/跨语言同义，2 对同名异义，2 对上下位，2 对相关但不等价）；规则基线模拟离线融合（别名/规范名完全一致，或融合分数 ≥0.90 且名称相似度 ≥0.90 且类型兼容）；LLM 判别使用 `_llm_judge_merge`（严格提示：`equivalent` 且 confidence ≥ 0.75 才合并；`distinct / related / contains` 不合并）：

| # | 类别 | 实体 A | 实体 B | 期望等价 | 融合分 | 规则基线 | LLM | LLM 结果 |
|---|---|---|---|---|---|---|---|---|
| 1 | 同义异名 | 哈希表 | 散列表 | 是 | 0.389 | 不合并 ✗ | 合并 ✓ | equivalent |
| 2 | 同义异名 | 二叉查找树 | 二叉搜索树 | 是 | 0.587 | 不合并 ✗ | 合并 ✓ | equivalent |
| 3 | 同义异名 | 堆栈 | 栈 | 是 | 0.607 | 不合并 ✗ | 合并 ✓ | equivalent |
| 4 | 跨语言同义 | 机会成本 | opportunity cost | 是 | 0.225 | 不合并 ✗ | 合并 ✓ | equivalent |
| 5 | 同名异义 | 堆（数据结构：完全二叉树/优先队列） | 堆（内存：动态分配区域） | 否 | 0.607 | 合并 ✗ | 不合并 ✓ | distinct |
| 6 | 同名异义 | 函数（数学映射） | 函数（编程子程序） | 否 | 0.575 | 合并 ✗ | 不合并 ✓ | distinct |
| 7 | 上下位 | 二叉树 | 二叉搜索树 | 否 | 0.555 | 不合并 ✓ | 不合并 ✓ | contains |
| 8 | 相关不等价 | 栈 | 调用栈 | 否 | 0.496 | 不合并 ✓ | 不合并 ✓ | related |
| 9 | 上下位 | 弹性 | 需求价格弹性 | 否 | 0.595 | 不合并 ✓ | 不合并 ✓ | contains |
| 10 | 相关不等价 | 进程 | 线程 | 否 | 0.499 | 不合并 ✓ | 不合并 ✓ | distinct |

| 方法 | TP | FP | TN | FN | 精确率 | 召回率 | F1 | 准确率 |
|---|---|---|---|---|---|---|---|---|
| 规则基线（模拟离线融合） | 0 | 2 | 4 | 4 | 0.000 | 0.000 | 0.000 | **0.400** |
| LLM 判别（严格提示） | 4 | 0 | 6 | 0 | 1.000 | 1.000 | 1.000 | **1.000** |

**过程发现（重要）**：第一版 `_llm_judge_merge` 提示较宽松，DeepSeek 对 10 对样本全部输出 `equivalent`（包括同名异义的「堆 vs 堆」「函数 vs 函数」及上下位「二叉树 vs 二叉搜索树」），准确率仅 0.4——**LLM 会自动被相同名称或相近主题诱导**。随后把判别规则明确化（先看 description 含义、定义 equivalent/contains/related/distinct 四类判定标准、equivalent 要求 confidence≥0.75、同义可跨语言），LLM 达到 10/10。该修正同时应用于融合管线中的同名异义核验。

**局限**：基准仅 10 对、由本项目自行构造，非独立盲测；未覆盖版本冲突、条件差异（同名方法在不同适用条件下不等价）、多义词、长尾领域术语与噪声 OCR；结论只能说明「严格提示下的 LLM 判别在这组困难样本上有效」，不能外推为通用语义融合高准确率。

---

## 8. 个性化教学对照实验（同一目标，不同学习历史）

脚本：`backend/run_personalization_check.py`（离线确定性引擎，避免模型随机性干扰；结果写 `docs/personalization_check_results.json`）；同一 3 本样例教材、同一学习目标「掌握哈希表并能应用」（apply，聚焦哈希表，预算 600 分钟）、同一目标任务「哈希表·应用练习」，仅学习者历史不同：

- **学习者 A（薄弱型，user 102）**：在哈希表的全部先修单元（时间复杂度、线性表、查找）的每个任务上连续答错 2 次，共 12 次作答；先修状态掌握度约 0.063（understand）/0.136（apply），证据 2 条；
- **学习者 B（进阶型，user 103）**：先修单元 understand 任务各答对 1 次（掌握度 0.676）；apply 任务持续答对直至掌握度 ≥0.70（最终 0.727，证据 4 条），共 15 次作答；先修任务全部 completed 且达到巩固标准。

| 对比维度 | 学习者 A（薄弱型） | 学习者 B（进阶型） | 是否不同 |
|---|---|---|---|
| 下一步推荐动作 | **REMEDIATE 针对性补救**（「时间复杂度」的概念理解掌握度仅约 6%，存在明确知识缺口，先进行针对性补救讲解） | **INTRODUCE 引入新知识**（「哈希表」的概念理解尚无学习证据，且所有硬性先修任务均已完成，建议先引入新知识） | ✅ 不同 |
| 推荐任务 | 时间复杂度（概念理解），优先级 0.4613，学习阶段「已学习（进行中）」 | 哈希表（概念理解），优先级 0.4972，学习阶段「未开始」 | ✅ 不同 |
| 目标任务「哈希表·应用练习」的根因诊断 | 检查 3 个先修单元，发现 3 条根因假设：线性表、查找、时间复杂度（均 low_mastery，掌握度约 0.136）；首要根因 **线性表**（路径 哈希表→线性表），计划：先诊断线性表 → 补救讲解+练习 → 同时关注查找、时间复杂度 → 回到哈希表 | 检查 3 个先修单元，**未发现明显先修缺口**（primary=None）；计划：先修无缺口，更可能是当前单元理解/题目或偶然失误，建议在哈希表内做诊断性提问或换题 | ✅ 不同 |
| 推荐任务的材料（自动动作） | **针对性补救** · 时间复杂度（概念理解）：基于薄弱点生成补救讲解 | **引入新知识** · 哈希表（概念理解）：首次引入材料 | ✅ 不同 |
| 证据依据 | 根因假设与推荐理由均引用状态证据（掌握度、证据数、置信度、路径），可逐条追溯 | 同左；诊断列出 3 个已检查先修单元但均无缺口，不虚构根因 | ✅ 有据可查 |

**结论**：系统能在相同目标与相同教材下，仅依据不同的纵向学习历史证据，生成不同的诊断、教学动作、推荐任务与材料，满足「个性化教学对照」的机制要求。**局限**：这是离线确定性引擎下的机制验证；任务类型/题目内容的变化主要来自推荐任务不同（A 补救概念理解、B 新引入概念），而非同一题目的自适应难度调节；未在真实学生数据上验证学习效果。配置 LLM 后材料措辞会进一步个性化（参见第 6 节材料输出）。

---

## 9. 人工质量审查与局限

### 9.1 做得好的方面

- **真实教材可建课**：3 份真实章节文本（共 21 万+ 字符）均成功自动生成结构完整的课程：单元与教材编号小节一致（7/7、8/8、4/4）、顺序一致、来源页/引文可追溯；未使用任何学科专用规则；
- **跨教材融合有效且保守**：两本真实入门经济学教材合并出 10 个跨教材同一概念（含跨语言/同义/缩写），全部人工判定合理，保留各自表述且无重复节点；LLM 判别对同名异义与上下位关系能正确拒绝；
- **真实 LLM 六环节打通、可回退**：最终轮 71 次调用 0 失败；材料、数值题、LLM 评分、英文问答均有可用输出；评分对比显示 LLM 能识别规则评分误判的「关键词堆砌但概念错误」回答；
- **先修图谱 × 记忆耦合已进入教学**：多跳根因诊断在 A/B 对照中给出不同根因与计划，并在 full_check K 组 10 项断言中验证。

### 9.2 主要局限与风险（必须如实披露）

| 局限 | 证据/表现 | 影响与改进方向 |
|---|---|---|
| **先修关系自动推断弱** | 真实教材 3 个场景中 LLM 输出关系多为 part_of/related_to/contrasts_with，未观察到跨小节 prerequisite；课程先修依赖实际只有同单元层级 | 当前真实教材的「先修闭包/根因诊断」依赖的先修图较弱，根因诊断多退化为「同单元/邻接」；需专门用 LLM + 结构化 cues 推断并人工/规则校验先修关系 |
| 关系端点未对齐 | A 7/129（5.4%）、B 7/245（2.9%）、C 0/153 未对齐 | 关系丢失/断边；可对 LLM 输出关系端点做名称归一/二次对齐 |
| 对齐基准规模与独立性 | 基准 10 对由本项目构建；真实两书合并结果仅人工核查 10 个合并节点，未做完整金标准召回/精确率统计 | 无法量化真实教材上的对齐 P/R/F1；需独立标注、多领域、更大样本（含同名异义/版本冲突/条件差异） |
| LLM 行为不一致性 | 相同材料不同轮次 LLM 曾产生不同单元数（4↔15）与不同合并/拒绝判断；同名概念合并阈值波动 | 已加入章节标题约束、温度 0、严格 prompt 与单元排序，使单元数稳定；但细粒度实体/关系仍会有波动；生产需缓存、版本记录、人工复核与一致性校验 |
| LLM 输出语言 | 英文教材的实体描述/材料主要为中文（prompt 要求原文语言未完全遵守） | 对中文用户可接受，但如需多语言课程需强制校验语言或单独提示 |
| 描述/实体类型质量 | 人物、著作、专栏名词较多、类型多归为 Concept；节标题「Careers in Psychology」也被建为单元 | 对「职业介绍」类非核心小节缺少价值筛选；可增加课程目标相关度/教学价值过滤与教师审核 |
| 规则与 LLM 评分各有偏差 | 规则对关键词丰富的错误回答给 0.7867/correct；LLM 对较完整回答给 0.545/partial（偏严） | 不能仅依赖任一评分；需 LLM/句向量/规则多评分器、答案与评分校准、人工复核队列；代码题无执行沙箱 |
| 跨语言检索 | 中文问题检索英文教材片段失败，LLM 如实拒答 | 需多语言句向量/翻译查询改写；当前建议提问语言与教材一致 |
| 样本与模型单一 | 仅 DeepSeek deepseek-chat；每本教材仅 1–2 章；未测其他模型、成本/延迟、并发 | 后续扩展多模型对比、更大章节/整书、成本与延迟统计 |
| 演示环境与密钥 | API Key 由用户提供，仅环境变量注入；演示库保持离线 heuristic 模式（避免无意消耗额度） | 想在前端体验 LLM 模式时按操作指南第 5 节设置环境变量后重启后端即可 |

### 9.3 对「验收场景」的最终判定

| 验收场景 | 判定 | 依据 |
|---|---|---|
| 场景 A：未知教材自主建课 | **基本通过（先修关系推断不通过）** | 单元/细节/任务/来源/编排均可自动生成且与教材章节一致；但先修关系未能从真实文本中充分推断，图谱驱动先修约束的真实性仍需加强 |
| 场景 B：多教材融合 | **基本通过** | 10 个跨教材合并节点人工判定合理、表述互补保留、无重复节点；但规模小、无独立金标准、先修关系缺失 |
| 场景 C：个性化教学对照 | **通过（机制层面）** | 同一目标下两名不同历史学习者得到不同推荐动作/任务、不同根因诊断、不同材料动作；证据链可追溯；未验证真实学习效果 |

---

## 10. 复现方式

```powershell
# 1) 设置真实 LLM（示例为 DeepSeek；API Key 请替换为自己的，不要写入文件）
$env:EDUTRACE_LLM_API_KEY  = "sk-你的Key"
$env:EDUTRACE_LLM_BASE_URL = "https://api.deepseek.com"
$env:EDUTRACE_LLM_MODEL    = "deepseek-chat"
$env:EDUTRACE_LLM_TIMEOUT  = "90"
$env:PYTHONIOENCODING      = "utf-8"

# 2) 真实 LLM 验证（约 4–5 分钟、70+ 次调用；使用独立临时数据库，不影响演示库）
python -X utf8 backend\run_llm_validation.py      # 写出 docs/llm_validation_results.json

# 3) 个性化对照实验（离线、约 5 秒）
python -X utf8 backend\run_personalization_check.py  # 写出 docs/personalization_check_results.json

# 4) 重新抓取真实教材（可选，需要网络）
python -X utf8 backend\fetch_openstax.py principles-economics-2e 1 2 --out backend\eval_materials\openstax_principles-economics-2e_ch1-2.txt
python -X utf8 backend\fetch_openstax.py psychology-2e 1 --out backend\eval_materials\openstax_psychology-2e_ch1.txt
python -X utf8 backend\fetch_libretexts.py --out backend\eval_materials\libretexts_curtis-irvine_micro_ch1-2.txt
```

> 注意：真实 LLM 验证会消耗模型 API 额度；离线测试、全链路检验、消融评测默认强制/使用启发式模式，不需要 Key。`GET /api/health` 的 `llm.calls/successes/failures/last_error` 可用于查看运行中服务的实际 LLM 调用情况。
