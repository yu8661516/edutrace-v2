export const TASK_STATUS: Record<string, string> = {
  not_started: "未开始",
  in_progress: "学习中",
  completed: "已完成",
};

export const CATEGORY: Record<string, string> = {
  core: "核心必学",
  prerequisite: "前置必学",
  extension: "拓展选学",
};

export const ACTION: Record<string, string> = {
  INTRODUCE: "引入",
  EXPLAIN: "讲解",
  DEMONSTRATE: "示例演示",
  HINT: "提示",
  DIAGNOSE: "诊断",
  REMEDIATE: "补救",
  PRACTICE: "练习",
  ASSESS: "评估",
  REVIEW: "复习",
  ADVANCE: "推进",
  REPLAN: "重规划",
};

export const DIM_ZH: Record<string, string> = {
  remember: "记忆",
  understand: "理解",
  apply: "应用",
  analyze: "分析",
};

export const DEPTH_ZH: Record<string, string> = {
  understand: "理解（understand）",
  apply: "应用（apply）",
  analyze: "分析（analyze）",
};

export const DEPTH_SHORT: Record<string, string> = {
  understand: "理解",
  apply: "应用",
  analyze: "分析",
};

export const LEVEL_ZH: Record<string, string> = {
  understand: "理解",
  apply: "应用",
  analyze: "分析",
};

export const QUESTION_TYPE_ZH: Record<string, string> = {
  single_choice: "单选题",
  multiple_choice: "多选题",
  true_false: "判断题",
  fill_blank: "填空题",
  short_answer: "简答题",
  numeric: "计算题",
  code: "编程题",
};

export const CLAIM_STATUS: Record<string, string> = {
  active: "生效",
  superseded: "已被替代",
  disputed: "争议中",
  retracted: "已撤回",
  forgotten: "已遗忘",
  resolved: "已解决",
};

export const CHANGE_KIND: Record<string, string> = {
  new: "首次建立",
  updated: "证据更新",
  unchanged: "保持不变",
  conflict_opened: "矛盾出现（新增争议声明）",
  conflict_confirmed: "矛盾确认（新声明生效）",
  conflict_pending: "矛盾待定",
  conflict_false_alarm: "判定误报（恢复旧声明）",
  manual_correct: "人工修正",
};

export const EVENT_ZH: Record<string, string> = {
  course_created: "课程创建",
  material_served: "材料投放",
  question_generated: "题目生成",
  answer_submitted: "提交作答",
  task_started: "任务开始",
  task_completed: "任务完成",
  task_reopened: "任务重开",
  review_completed: "复习完成",
  memory_conflict: "记忆冲突出现",
  memory_conflict_resolved: "记忆冲突解决",
  memory_updated: "记忆声明更新",
  memory_corrected: "人工修正记忆",
  memory_forgotten: "遗忘记忆",
  memory_migrated: "跨课程记忆迁移",
  review_served: "复习投放",
  question_asked: "课程问答",
};

export const RELATION_ZH: Record<string, string> = {
  prerequisite: "先修",
  related_to: "相关",
  related: "相关",
  contains: "包含",
  part_of: "属于",
  belongs_to: "属于",
  example_of: "示例",
  misconception_of: "误区",
  contrasts_with: "对比",
  contrast: "对比",
  applies_to: "应用于",
};

export const NODE_TYPE_ZH: Record<string, string> = {
  Concept: "概念",
  Principle: "原理",
  Proposition: "命题",
  Method: "方法",
  Formula: "公式",
  Skill: "技能",
  Example: "示例",
  Condition: "条件",
  Misconception: "误区",
  Resource: "资源",
  KnowledgeUnit: "知识单元",
};

export const NODE_TYPE_COLOR: Record<string, string> = {
  Concept: "#4f46e5",
  Principle: "#0891b2",
  Proposition: "#0d9488",
  Method: "#d97706",
  Formula: "#c026d3",
  Skill: "#059669",
  Example: "#64748b",
  Condition: "#78716c",
  Misconception: "#dc2626",
  Resource: "#94a3b8",
  KnowledgeUnit: "#4f46e5",
};

export function masteryColor(m: number | null | undefined): string {
  if (m === null || m === undefined) return "#cbd5e1";
  if (m >= 0.8) return "#15803d";
  if (m >= 0.65) return "#65a30d";
  if (m >= 0.45) return "#d97706";
  if (m >= 0.25) return "#ea580c";
  return "#dc2626";
}

export function masteryLabel(m: number | null | undefined): string {
  if (m === null || m === undefined) return "未评估";
  if (m >= 0.8) return "熟练";
  if (m >= 0.65) return "掌握";
  if (m >= 0.45) return "发展中";
  if (m >= 0.25) return "薄弱";
  return "未掌握";
}

export function fmtPct(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  return `${(Number(v) * 100).toFixed(digits)}%`;
}

export function fmtDate(s: string | null | undefined): string {
  if (!s) return "—";
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** 将学习事件（learning_events.payload）描述为可读中文，供学习中心与记忆管理共用。 */
export function eventSummary(e: any): string {
  const p = e.payload || {};
  const pct = (v: any) => (v === null || v === undefined || Number.isNaN(Number(v)) ? "—" : `${Math.round(Number(v) * 100)}%`);
  const unit = p.unit_title || (p.unit_id ?? e.unit_id ? `单元 #${p.unit_id ?? e.unit_id}` : "");
  const dim = p.dimension_zh || DIM_ZH[p.dimension] || "";
  const target = unit && dim ? `「${unit} · ${dim}」` : unit ? `「${unit}」` : "";
  switch (e.event_type) {
    case "answer_submitted":
      return `作答：得分 ${Math.round((p.score ?? 0) * 100)}（${p.result || "—"}）· 证据强度 ${p.evidence_strength ?? "—"} · 评分置信度 ${p.grading_confidence ?? "—"}${p.requires_review ? " · 需人工复核" : ""}${p.simulated ? " · 演示模拟" : ""}`;
    case "task_started": {
      const reasonMap: Record<string, string> = { material_served: "投放学习材料", question_generated: "生成练习题目" };
      const reason = p.simulated ? "演示模拟历史" : reasonMap[p.reason] || p.reason || "进入学习";
      return `开始任务「${p.task_title || `#${p.task_id}`}」：${reason}`;
    }
    case "task_completed":
      return `完成任务「${p.task_title || `#${p.task_id}`}」${p.score != null ? `，得分 ${Math.round(Number(p.score) * 100)}` : ""}${p.simulated ? "（演示模拟）" : ""}`;
    case "task_reopened":
      return `任务「${p.task_title || `#${p.task_id}`}」重新打开：${p.reason || "证据显示尚未稳定掌握"}`;
    case "review_completed":
      return `完成一次复习${p.note ? `：${p.note}` : ""}`;
    case "memory_conflict": {
      const dir = p.direction === "low_to_high" ? "低掌握 → 高可信正确" : p.direction === "high_to_low" ? "高掌握 → 高可信错误" : "方向未知";
      return `冲突出现：${target}${p.previous_mastery != null ? `原掌握度约 ${pct(p.previous_mastery)}，` : ""}出现强相反证据（${dir}），已新增争议声明${p.disputed_claim_id ? ` #${p.disputed_claim_id}` : ""} 待诊断`;
    }
    case "memory_conflict_resolved": {
      const text = p.resolution === "false_alarm" ? "判定为误报，恢复旧判断" : "确认新状态，新声明生效";
      const change = p.mastery_before != null && p.mastery_after != null ? `，掌握度 ${pct(p.mastery_before)} → ${pct(p.mastery_after)}` : "";
      return `冲突解决：${target}${text}${change}${p.claim_id ? `，生效声明 #${p.claim_id}` : ""}`;
    }
    case "memory_updated": {
      const kind = CHANGE_KIND[p.change_kind] || "声明更新";
      const b = p.before || {};
      const a = p.after || {};
      const numeric = b.mastery != null && a.mastery != null;
      return `${target}${kind}${numeric ? `：掌握度 ${pct(b.mastery)} → ${pct(a.mastery)}，置信度 ${pct(b.confidence)} → ${pct(a.confidence)}` : ""}${p.claim_id ? `（声明 #${p.claim_id} ${CLAIM_STATUS[p.claim_status] || p.claim_status || ""}）` : ""}`;
    }
    case "memory_corrected":
      return `人工修正${target}为 ${pct(p.mastery)}：${p.reason || "人工修正"}`;
    case "memory_forgotten": {
      const removed = Array.isArray(p.removed_states) ? p.removed_states.length : 0;
      return `遗忘记忆${target ? `：${target}` : ""}${removed ? `，移除 ${removed} 条状态` : ""}，相关声明已标记为已遗忘`;
    }
    case "memory_migrated": {
      const dims = Array.isArray(p.dimensions) && p.dimensions.length ? `（${p.dimensions.map((d: string) => DIM_ZH[d] || d).join("、")}）` : "";
      const mode = p.mode === "diagnostic_reference" ? "参考迁移，待诊断验证" : "继承记忆";
      return `跨课程迁移：从《${p.source_course_title || `课程 #${p.source_course_id ?? "—"}`}》${mode}「${p.unit_title || "单元"}」${dims}`;
    }
    case "material_served":
      return `投放学习材料「${p.task_title || `任务 #${p.task_id}`}」（${ACTION[p.action] || p.action || "自动"}）`;
    case "review_served":
      return `投放复习材料（${ACTION[p.action] || p.action || "REVIEW"}）`;
    case "question_generated":
      return `生成${QUESTION_TYPE_ZH[p.question_type] || p.question_type || ""}题目（${p.purpose || "practice"}）`;
    case "question_asked": {
      const n = Array.isArray(p.cited_chunk_ids) ? p.cited_chunk_ids.length : 0;
      return `课程问答：${String(p.question || "").slice(0, 80)}${n ? `（引用 ${n} 条教材片段）` : ""}`;
    }
    case "course_created":
      return `课程「${p.title || ""}」创建${p.task_count != null ? `，共 ${p.task_count} 个任务` : ""}`;
    default:
      return `${EVENT_ZH[e.event_type] || e.event_type || "事件"}：${JSON.stringify(p).slice(0, 140)}`;
  }
}
