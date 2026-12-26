"""API 请求数据模型。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class RegisterRequest(BaseModel):
    username: str
    password: str
    name: str = ""
    email: str = ""


class LoginRequest(BaseModel):
    username: str
    password: str


class CourseFromSamplesRequest(BaseModel):
    title: str = Field(default="演示课程")
    goal: str = ""
    depth: str = "apply"
    time_budget_minutes: int = 240
    sample_files: Optional[List[str]] = None
    focus_topics: List[str] = []
    preferences: Dict[str, Any] = {}
    user_id: int = 1


class ReplanRequest(BaseModel):
    goal: Optional[str] = None
    depth: Optional[str] = None
    time_budget_minutes: Optional[int] = None
    focus_topics: Optional[List[str]] = None
    preferences: Optional[Dict[str, Any]] = None


class AnswerRequest(BaseModel):
    question_id: int
    response: str = ""


class AskRequest(BaseModel):
    question: str


class CorrectMemoryRequest(BaseModel):
    unit_id: int
    dimension: str
    mastery: float
    reason: str = "教师/学生手动修正"
    source: str = "teacher"  # teacher：教师/系统审核修正；student：学生自述修正（置信度较低）


class ExplainRequest(BaseModel):
    mode: str = "simple"  # simple / example / prereq / contrast
    selection: Optional[str] = None
    source_chunk_id: Optional[int] = None
    paragraph_index: Optional[int] = None


class ForgetMemoryRequest(BaseModel):
    unit_id: int
    dimension: Optional[str] = None


class SeedDemoRequest(BaseModel):
    force: bool = False
    user_id: int = 1
