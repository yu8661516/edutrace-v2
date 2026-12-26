export type AnyMap = Record<string, any>;

export interface AuthUser {
  id: number;
  username: string | null;
  name: string;
  email?: string | null;
  created_at?: string | null;
}

export interface CourseSummary {
  id: number;
  title: string;
  goal: string;
  depth: string;
  depth_zh: string;
  time_budget_minutes: number;
  preferences: AnyMap;
  status: string;
  created_at: string | null;
  updated_at?: string | null;
  document_count: number;
  unit_count: number;
  task_count: number;
  completed_tasks: number;
  completion_rate: number;
  planned_minutes: number;
  feasible?: boolean | null;
  coverage_rate?: number | null;
  extraction_mode?: string | null;
  weak_unit_count: number;
  error?: string | null;
}

export interface TaskView {
  id: number;
  course_id: number;
  unit_id: number;
  title: string;
  level: string;
  level_zh: string;
  objectives: string[];
  order_index: number;
  estimated_minutes: number;
  category: string;
  category_zh: string;
  status: string;
  unit_title?: string | null;
  difficulty?: number | null;
  relevance?: number;
  prerequisites: { task_id: number; title: string; dep_type: string; completed: boolean }[];
  meta?: AnyMap;
  unit_state?: AnyMap;
  mastery_stage?: string;
  mastery_stage_zh?: string;
  consolidation?: boolean;
}

export interface UnitView {
  id: number;
  node_id: number;
  title: string;
  aliases: string[];
  description: string;
  learning_objectives: string[];
  prerequisite_unit_ids: number[];
  difficulty: number;
  estimated_minutes: number;
  assessment_capabilities: string[];
  detail_names: string[];
  last_category?: string | null;
  goal_relevance?: number | null;
  source_count: number;
  states: Record<string, AnyMap>;
  mastery_avg: number | null;
  conflict: boolean;
}

export interface CompileReport {
  included_units?: AnyMap[];
  target_unit_titles?: string[];
  total_estimated_minutes?: number;
  budget_minutes?: number;
  feasible?: boolean;
  coverage_rate?: number;
  prerequisite_coverage?: number;
  warnings?: string[];
  excluded_units?: AnyMap[];
  [k: string]: any;
}

export interface CourseDetail extends CourseSummary {
  compile_report: CompileReport;
  migration: { inherited?: AnyMap[]; diagnostic_required?: AnyMap[]; skipped?: AnyMap[] };
  graph_stats: AnyMap;
  steps: AnyMap[];
  llm: AnyMap;
  documents: AnyMap[];
  units: UnitView[];
  tasks: TaskView[];
  seed?: AnyMap;
  replan_report?: CompileReport;
}

export interface Recommendation {
  action: string;
  action_zh: string;
  rationale: string;
  task: TaskView | null;
  task_id: number | null;
  is_review: boolean;
  all_completed: boolean;
  priority: { score: number; components: AnyMap } | null;
  state: AnyMap | null;
  ranked_available?: AnyMap[];
  consolidation?: boolean;
  mastery_stage?: string;
  mastery_stage_zh?: string;
}

export interface SampleFile {
  filename: string;
  name?: string;
  title?: string;
  [k: string]: any;
}
