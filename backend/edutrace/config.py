"""全局配置。默认使用本地 SQLite 数据库，便于零依赖启动原型。"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent          # backend/
PROJECT_ROOT = BASE_DIR.parent

DATA_DIR = Path(os.getenv("EDUTRACE_DATA_DIR", str(BASE_DIR / "data"))).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

DB_URL = os.getenv(
    "EDUTRACE_DB_URL",
    "sqlite:///" + (DATA_DIR / "edutrace.db").as_posix(),
)

SAMPLE_DIR = Path(os.getenv("EDUTRACE_SAMPLE_DIR", str(BASE_DIR / "sample_data")))

# 教学调度优先级权重 P = aG + bW + gU + dF + eB - lC
PRIORITY_WEIGHTS = {
    "goal": 0.25,
    "weakness": 0.23,
    "uncertainty": 0.15,
    "forgetting": 0.15,
    "impact": 0.12,
    "cost": 0.10,
}

# 认知能力维度（与学科无关）
DIMENSIONS = ["remember", "understand", "apply", "analyze"]
DIMENSION_ZH = {
    "remember": "记忆识别",
    "understand": "概念理解",
    "apply": "独立应用",
    "analyze": "分析迁移",
}

# 课程深度 -> 每个知识单元生成的教学任务层级
DEPTH_LEVELS = {
    "understand": ["understand"],
    "apply": ["understand", "apply"],
    "analyze": ["understand", "apply", "analyze"],
}
DEPTH_ZH = {
    "understand": "理解概念",
    "apply": "应用方法",
    "analyze": "独立分析",
}
DEPTH_ALIASES = {
    "understand": "understand", "理解": "understand", "basic": "understand", "概念": "understand",
    "apply": "apply", "应用": "apply", "standard": "apply", "实践": "apply",
    "analyze": "analyze", "分析": "analyze", "master": "analyze", "深入": "analyze", "迁移": "analyze",
}


def normalize_depth(value) -> str:
    """把课程深度规范化为 understand / apply / analyze；非法值抛出 ValueError。"""
    key = str(value if value is not None else "apply").strip().lower()
    if key not in DEPTH_ALIASES:
        raise ValueError(f"不支持的认知深度：{value}（可选：understand / apply / analyze）")
    return DEPTH_ALIASES[key]
LEVEL_DIMENSION = {
    "understand": "understand",
    "apply": "apply",
    "analyze": "analyze",
}
LEVEL_ZH = {
    "understand": "概念理解",
    "apply": "应用练习",
    "analyze": "分析迁移",
}
# 同一单元多个层级任务的时间分配
LEVEL_TIME_WEIGHTS = {
    1: {"understand": 1.0},
    2: {"understand": 0.45, "apply": 0.55},
    3: {"understand": 0.35, "apply": 0.35, "analyze": 0.30},
}

TASK_COMPLETED_THRESHOLD = 0.70
REVIEW_FORGETTING_THRESHOLD = 0.12

# 长期记忆细节规则（降低新手误报冲突、避免无效复习延长半衰期）
REVIEW_MIN_INTERVAL_DAYS = 0.5          # 间隔不足半天的重复作答不计为有效复习
LOW_TO_HIGH_MIN_PRIOR_EVIDENCE = 2      # 低→高冲突至少需要已有 2 条证据，避免新手首次答对即触发冲突

# 掌握标准与“已通过但未掌握”的巩固阈值
MASTERY_READY_THRESHOLD = 0.80          # 已掌握：更新时掌握度 ≥ 0.80
MASTERY_READY_CONFIDENCE = 0.60         # 且置信度 ≥ 0.60
MASTERY_READY_MIN_EVIDENCE = 2          # 且证据数 ≥ 2
CONSOLIDATION_THRESHOLD = 0.45          # 任务已通过但掌握度 < 0.45：优先巩固，不直接推进后续内容
REVIEW_CONSOLIDATION_MIN_MASTERY = 0.45
