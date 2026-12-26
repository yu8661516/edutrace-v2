"""通用知识本体：与具体学科无关的节点类型、关系类型与能力维度。"""
from __future__ import annotations

CORE_NODE_TYPES = [
    "Concept",       # 概念与定义
    "Principle",     # 原理与规律
    "Proposition",   # 命题、定理与结论
    "Method",        # 方法、算法与流程
    "Formula",       # 公式与计算关系
    "Skill",         # 需要掌握的能力
    "Example",       # 案例与示例
    "Condition",     # 条件与约束
    "Misconception", # 常见误解与错误模式
    "Resource",      # 教材片段及其他学习资源
]

RELATION_TYPES = [
    "prerequisite",  # 先修依赖
    "part_of",       # 组成/属于
    "related_to",    # 关联
    "derived_from",  # 推导来源
    "applies_to",    # 应用于
    "contrasts_with",# 对比/易混淆
    "variant_of",    # 变体
    "example_of",    # 例证
]

NODE_TYPE_ZH = {
    "Concept": "概念",
    "Principle": "原理",
    "Proposition": "命题/定理",
    "Method": "方法",
    "Formula": "公式",
    "Skill": "技能",
    "Example": "案例",
    "Condition": "条件",
    "Misconception": "常见误区",
    "Resource": "资源",
}

RELATION_ZH = {
    "prerequisite": "先修",
    "part_of": "组成",
    "related_to": "相关",
    "derived_from": "推导",
    "applies_to": "应用",
    "contrasts_with": "对比",
    "variant_of": "变体",
    "example_of": "例证",
}

_NODE_ALIASES = {
    "概念": "Concept", "定义": "Concept", "术语": "Concept", "concept": "Concept",
    "原理": "Principle", "规律": "Principle", "定律": "Principle", "principle": "Principle",
    "命题": "Proposition", "定理": "Proposition", "结论": "Proposition", "proposition": "Proposition",
    "方法": "Method", "算法": "Method", "流程": "Method", "步骤": "Method", "method": "Method",
    "公式": "Formula", "formula": "Formula",
    "技能": "Skill", "能力": "Skill", "skill": "Skill",
    "案例": "Example", "示例": "Example", "例子": "Example", "example": "Example",
    "条件": "Condition", "约束": "Condition", "condition": "Condition",
    "误区": "Misconception", "常见误区": "Misconception", "错误模式": "Misconception",
    "misconception": "Misconception",
    "资源": "Resource", "resource": "Resource",
}

_REL_ALIASES = {
    "先修": "prerequisite", "前置": "prerequisite", "prerequisite": "prerequisite",
    "组成": "part_of", "属于": "part_of", "包含": "part_of", "part_of": "part_of",
    "相关": "related_to", "关联": "related_to", "related_to": "related_to",
    "推导": "derived_from", "来源": "derived_from", "derived_from": "derived_from",
    "应用": "applies_to", "applies_to": "applies_to",
    "对比": "contrasts_with", "易混淆": "contrasts_with", "contrasts_with": "contrasts_with",
    "变体": "variant_of", "variant_of": "variant_of",
    "例证": "example_of", "example_of": "example_of",
}


def normalize_node_type(raw: str) -> str:
    raw = (raw or "").strip()
    if raw in CORE_NODE_TYPES:
        return raw
    return _NODE_ALIASES.get(raw) or _NODE_ALIASES.get(raw.lower()) or raw or "Concept"


def normalize_relation_type(raw: str) -> str:
    raw = (raw or "").strip()
    if raw in RELATION_TYPES:
        return raw
    return _REL_ALIASES.get(raw) or _REL_ALIASES.get(raw.lower()) or raw or "related_to"


# 能力维度：任务层级 -> 评价维度
LEVEL_TO_DIMENSION = {
    "understand": "understand",
    "apply": "apply",
    "analyze": "analyze",
}


def capability_label(cap: str) -> str:
    return {
        "conceptual_understanding": "概念理解",
        "application": "方法应用",
        "analysis": "分析与迁移",
    }.get(cap, cap)
