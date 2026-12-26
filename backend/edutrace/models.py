"""SQLAlchemy 数据模型。

核心关系：
  教材资料 -> 文档片段 -> 知识实体/关系/来源 -> 知识单元 -> 课程 -> 教学任务 -> 评价
  学习事件(单一事实源) -> 学生知识状态 / 记忆声明 / 教学干预
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import declarative_base, relationship


def utcnow() -> datetime:
    """返回不带时区的 UTC 时间（SQLite 友好）。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


Base = declarative_base()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String(80), nullable=False, default="学习者")
    username = Column(String(40), nullable=True, unique=True, index=True)
    password_hash = Column(String(200), nullable=True)
    email = Column(String(120), nullable=True)
    created_at = Column(DateTime, default=utcnow)


class AuthSession(Base):
    """登录会话：只保存随机令牌的 SHA-256 摘要，便于撤销与过期控制。"""
    __tablename__ = "auth_sessions"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    created_at = Column(DateTime, default=utcnow)
    expires_at = Column(DateTime, nullable=False)
    last_used_at = Column(DateTime, default=utcnow)


class Course(Base):
    __tablename__ = "courses"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, default=1)
    title = Column(String(200), nullable=False)
    goal = Column(Text, default="")
    depth = Column(String(20), default="apply")
    time_budget_minutes = Column(Integer, default=240)
    preferences = Column(JSON, default=dict)
    status = Column(String(20), default="processing")  # processing/ready/failed
    meta = Column(JSON, default=dict)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class Document(Base):
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), default=1)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False)
    title = Column(String(240), nullable=False)
    filename = Column(String(260), nullable=False)
    doc_type = Column(String(20), default="md")
    version = Column(Integer, default=1)
    status = Column(String(20), default="parsed")
    page_count = Column(Integer, default=0)
    char_count = Column(Integer, default=0)
    meta = Column(JSON, default=dict)
    created_at = Column(DateTime, default=utcnow)


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey("documents.id"), nullable=False)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False)
    order_index = Column(Integer, default=0)
    chapter = Column(String(240), default="")
    section = Column(String(240), default="")
    page_start = Column(Integer, default=1)
    page_end = Column(Integer, default=1)
    text = Column(Text, nullable=False)
    embedding = Column(JSON, default=list)
    meta = Column(JSON, default=dict)


class KnowledgeNode(Base):
    __tablename__ = "knowledge_nodes"
    id = Column(Integer, primary_key=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    canonical_name = Column(String(200), nullable=False)
    node_type = Column(String(40), default="Concept")
    description = Column(Text, default="")
    aliases = Column(JSON, default=list)
    difficulty = Column(Integer, default=2)
    confidence = Column(Float, default=0.6)
    is_learning_unit = Column(Boolean, default=False)
    meta = Column(JSON, default=dict)
    created_at = Column(DateTime, default=utcnow)


class KnowledgeEdge(Base):
    __tablename__ = "knowledge_edges"
    id = Column(Integer, primary_key=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    source_id = Column(Integer, ForeignKey("knowledge_nodes.id"), nullable=False)
    target_id = Column(Integer, ForeignKey("knowledge_nodes.id"), nullable=False)
    relation_type = Column(String(40), nullable=False)
    weight = Column(Float, default=1.0)
    evidence = Column(JSON, default=list)
    meta = Column(JSON, default=dict)


class KnowledgeSource(Base):
    __tablename__ = "knowledge_sources"
    id = Column(Integer, primary_key=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    node_id = Column(Integer, ForeignKey("knowledge_nodes.id"), nullable=False)
    document_id = Column(Integer, ForeignKey("documents.id"), nullable=False)
    chunk_id = Column(Integer, ForeignKey("document_chunks.id"), nullable=True)
    page = Column(Integer, default=1)
    quote = Column(Text, default="")
    expression = Column(Text, default="")
    created_at = Column(DateTime, default=utcnow)


class KnowledgeUnit(Base):
    __tablename__ = "knowledge_units"
    id = Column(Integer, primary_key=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    node_id = Column(Integer, ForeignKey("knowledge_nodes.id"), nullable=False)
    title = Column(String(200), nullable=False)
    canonical_name = Column(String(200), nullable=False)
    aliases = Column(JSON, default=list)
    description = Column(Text, default="")
    knowledge_refs = Column(JSON, default=list)
    learning_objectives = Column(JSON, default=list)
    prerequisite_unit_ids = Column(JSON, default=list)
    difficulty = Column(Integer, default=2)
    estimated_minutes = Column(Integer, default=20)
    source_refs = Column(JSON, default=list)
    assessment_capabilities = Column(JSON, default=list)
    meta = Column(JSON, default=dict)


class CourseTask(Base):
    __tablename__ = "course_tasks"
    id = Column(Integer, primary_key=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    unit_id = Column(Integer, ForeignKey("knowledge_units.id"), nullable=False)
    title = Column(String(240), nullable=False)
    level = Column(String(20), default="understand")
    objectives = Column(JSON, default=list)
    order_index = Column(Integer, default=0)
    estimated_minutes = Column(Integer, default=20)
    category = Column(String(20), default="core")  # core/prerequisite/extension
    status = Column(String(20), default="not_started")  # not_started/in_progress/completed
    meta = Column(JSON, default=dict)


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    id = Column(Integer, primary_key=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    task_id = Column(Integer, ForeignKey("course_tasks.id"), nullable=False)
    depends_on_task_id = Column(Integer, ForeignKey("course_tasks.id"), nullable=False)
    dep_type = Column(String(20), default="hard")  # hard/recommended


class Assessment(Base):
    __tablename__ = "assessments"
    id = Column(Integer, primary_key=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    task_id = Column(Integer, ForeignKey("course_tasks.id"), nullable=False)
    unit_id = Column(Integer, ForeignKey("knowledge_units.id"), nullable=False)
    question_type = Column(String(30), nullable=False)  # single_choice/fill_blank/short_answer/numeric/code...
    prompt = Column(Text, nullable=False)
    options = Column(JSON, default=list)
    answer = Column(JSON, default=dict)
    rubric = Column(JSON, default=list)
    difficulty = Column(Integer, default=2)
    knowledge_refs = Column(JSON, default=list)
    evaluator_type = Column(String(30), default="objective")
    quality = Column(JSON, default=dict)
    meta = Column(JSON, default=dict)
    created_at = Column(DateTime, default=utcnow)


class LearningEvent(Base):
    __tablename__ = "learning_events"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    task_id = Column(Integer, ForeignKey("course_tasks.id"), nullable=True)
    unit_id = Column(Integer, ForeignKey("knowledge_units.id"), nullable=True)
    event_type = Column(String(40), nullable=False)
    payload = Column(JSON, default=dict)
    deleted = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utcnow, index=True)


class StudentState(Base):
    __tablename__ = "student_states"
    __table_args__ = (
        UniqueConstraint("user_id", "course_id", "unit_id", "dimension", name="uq_state"),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    unit_id = Column(Integer, ForeignKey("knowledge_units.id"), nullable=False)
    dimension = Column(String(20), nullable=False)
    mastery = Column(Float, default=0.3)
    confidence = Column(Float, default=0.0)
    evidence_count = Column(Integer, default=0)
    conflict = Column(Boolean, default=False)
    conflict_direction = Column(String(30), default="")
    needs_verification = Column(Boolean, default=False)
    last_evidence_score = Column(Float, nullable=True)
    review_count = Column(Integer, default=0)
    meta = Column(JSON, default=dict)
    updated_at = Column(DateTime, default=utcnow)


class MemoryClaim(Base):
    __tablename__ = "memory_claims"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    unit_id = Column(Integer, ForeignKey("knowledge_units.id"), nullable=False)
    dimension = Column(String(20), nullable=False)
    claim_text = Column(Text, default="")
    mastery = Column(Float, default=0.3)
    confidence = Column(Float, default=0.0)
    status = Column(String(20), default="active")  # active/superseded/disputed/retracted/forgotten
    evidence_event_ids = Column(JSON, default=list)
    version = Column(Integer, default=1)
    meta = Column(JSON, default=dict)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow)


class TeachingIntervention(Base):
    __tablename__ = "teaching_interventions"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False, index=True)
    task_id = Column(Integer, ForeignKey("course_tasks.id"), nullable=True)
    unit_id = Column(Integer, ForeignKey("knowledge_units.id"), nullable=True)
    action = Column(String(30), nullable=False)
    rationale = Column(Text, default="")
    meta = Column(JSON, default=dict)
    created_at = Column(DateTime, default=utcnow)


class StudentPreference(Base):
    __tablename__ = "student_preferences"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_pref"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    key = Column(String(60), nullable=False)
    value = Column(Text, default="")
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class LearningPlan(Base):
    __tablename__ = "learning_plans"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False)
    plan = Column(JSON, default=dict)
    generated_at = Column(DateTime, default=utcnow)
