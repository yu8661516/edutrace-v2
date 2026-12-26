"""EduTrace FastAPI 应用。

启动：uvicorn edutrace.api.app:app --reload --port 8000
文档：http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import __version__
from ..auth import (
    create_session,
    ensure_demo_account,
    hash_password,
    normalize_username,
    revoke_token,
    user_for_token,
    user_public,
    validate_password,
    validate_username,
    verify_password,
)
from ..config import DIMENSIONS, DIMENSION_ZH, LEVEL_ZH, DEPTH_ZH, UPLOAD_DIR, normalize_depth
from ..curriculum.compiler import compile_course
from ..db import get_db, init_db
from ..llm import get_llm
from ..memory.engine import correct_state, forget_state
from ..tutoring.diagnosis import diagnose_task
from ..models import (
    Assessment,
    Course,
    CourseTask,
    Document,
    DocumentChunk,
    KnowledgeEdge,
    KnowledgeNode,
    KnowledgeSource,
    KnowledgeUnit,
    LearningEvent,
    LearningPlan,
    MemoryClaim,
    StudentState,
    TaskDependency,
    TeachingIntervention,
    User,
    utcnow,
)
from ..pipeline import build_course_from_files, ensure_user
from ..seed_demo import list_sample_files, sample_paths, seed_demo_course
from ..serializers import (
    course_detail,
    course_summary,
    event_view,
    graph_view,
    memory_view,
    task_detail_view,
)
from ..tutoring.classroom import (
    create_question,
    explain_reading,
    learning_center,
    serve_material,
    serve_reading,
    submit_answer,
)
from ..tutoring.qa import answer_question
from ..tutoring.scheduler import (
    ACTION_ZH,
    due_reviews,
    next_recommendation,
    recommendation_for_task,
    weak_points,
)
from .schemas import (
    AnswerRequest,
    AskRequest,
    CorrectMemoryRequest,
    CourseFromSamplesRequest,
    ExplainRequest,
    ForgetMemoryRequest,
    LoginRequest,
    RegisterRequest,
    ReplanRequest,
    SeedDemoRequest,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    db = None
    from ..db import SessionLocal

    db = SessionLocal()
    try:
        ensure_demo_account(db)
        db.commit()
    finally:
        db.close()
    yield


app = FastAPI(
    title="EduTrace · 基于知识图谱与长期记忆的个性化教学智能体",
    version=__version__,
    description=(
        "知识引擎（解析·抽取·融合）→ 课程引擎（单元·编排）→ 教学引擎（调度·资源·评价·长期记忆）。"
        "未配置大模型时自动使用离线规则/模板引擎。"
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------------------------------- #
# 辅助
# --------------------------------------------------------------------------- #
def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    """从 Authorization: Bearer <token> 解析当前登录用户；未登录返回 401。"""
    token = _extract_bearer(authorization)
    user = user_for_token(db, token) if token else None
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="未登录或登录已过期，请先登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def _get_course(db: Session, course_id: int, user: Optional[User] = None) -> Course:
    course = db.get(Course, course_id)
    # 对非所有者统一返回 404，避免暴露他人课程是否存在
    if course is None or (user is not None and course.user_id != user.id):
        raise HTTPException(status_code=404, detail=f"课程 {course_id} 不存在")
    return course


def _clean_focus(topics: Any) -> List[str]:
    if topics is None:
        return []
    if isinstance(topics, str):
        raw = topics.replace("，", ",").replace("、", ",").replace("；", ",").replace(";", ",")
        return [x.strip() for x in raw.split(",") if x.strip()]
    if isinstance(topics, list):
        return [str(x).strip() for x in topics if str(x).strip()]
    return []


def _delete_course_rows(db: Session, course_id: int) -> None:
    # 记录本课程上传的源文件路径，数据库清理后同步移除，避免遗留孤立文件
    upload_paths: List[str] = []
    for doc in db.query(Document).filter(Document.course_id == course_id).all():
        sp = (doc.meta or {}).get("source_path")
        if sp:
            upload_paths.append(sp)
    for model in (
        Assessment,
        TeachingIntervention,
        MemoryClaim,
        StudentState,
        LearningEvent,
        LearningPlan,
        KnowledgeSource,
        KnowledgeEdge,
        TaskDependency,
        CourseTask,
        KnowledgeUnit,
        DocumentChunk,
        Document,
        KnowledgeNode,
    ):
        db.query(model).filter(model.course_id == course_id).delete(synchronize_session=False)
    db.query(Course).filter(Course.id == course_id).delete(synchronize_session=False)
    db.flush()
    upload_root = UPLOAD_DIR.resolve()
    for sp in upload_paths:
        try:
            p = Path(sp).resolve()
            if p.parent == upload_root and p.is_file():
                p.unlink()
        except OSError:
            pass


def _user_label(user_id: int) -> Dict[str, Any]:
    return {"user_id": user_id}


# --------------------------------------------------------------------------- #
# 健康检查 / 元数据 / 样例
# --------------------------------------------------------------------------- #
@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    samples = list_sample_files()
    return {
        "status": "ok",
        "version": __version__,
        "llm": get_llm().status(),
        "course_count": db.query(Course).count(),
        "sample_count": len(samples),
        "dimensions": [{"key": k, "zh": DIMENSION_ZH[k]} for k in DIMENSIONS],
        "levels": [{"key": k, "zh": v} for k, v in LEVEL_ZH.items()],
        "depths": [{"key": k, "zh": v} for k, v in DEPTH_ZH.items()],
        "actions": ACTION_ZH,
    }


@app.get("/api/meta")
def meta(db: Session = Depends(get_db)):
    return health(db)


@app.get("/api/samples")
def samples():
    return {"samples": list_sample_files()}


# --------------------------------------------------------------------------- #
# 账号认证（注册 / 登录 / 当前用户 / 退出）
# --------------------------------------------------------------------------- #
def _auth_payload(db: Session, user: User) -> Dict[str, Any]:
    token, sess = create_session(db, user.id)
    db.commit()
    return {
        "token": token,
        "token_type": "bearer",
        "expires_at": sess.expires_at.isoformat(),
        "user": user_public(user),
    }


@app.post("/api/auth/register")
def register(req: RegisterRequest, db: Session = Depends(get_db)):
    """注册独立账号并自动登录，后续课程与学习记忆均归属于该账号。"""
    try:
        username = validate_username(req.username)
        password = validate_password(req.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    existing = db.query(User).filter(func.lower(User.username) == username).first()
    if existing is not None:
        raise HTTPException(status_code=409, detail="该用户名已被注册，请换一个")
    email = (req.email or "").strip()[:120] or None
    if email and ("@" not in email or " " in email or email.startswith("@") or email.endswith("@")):
        raise HTTPException(status_code=400, detail="邮箱格式不正确")
    display_name = (req.name or "").strip()[:80] or username
    user = User(name=display_name, username=username, password_hash=hash_password(password), email=email)
    db.add(user)
    db.flush()
    return _auth_payload(db, user)


@app.post("/api/auth/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    username = normalize_username(req.username)
    user = db.query(User).filter(func.lower(User.username) == username).first()
    if user is None or not verify_password(req.password or "", user.password_hash):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    return _auth_payload(db, user)


@app.get("/api/auth/me")
def auth_me(user: User = Depends(get_current_user)):
    return {"user": user_public(user), "demo_account": user.id == 1 and user.username == "demo"}


@app.post("/api/auth/logout")
def logout(
    authorization: Optional[str] = Header(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    revoke_token(db, _extract_bearer(authorization))
    db.commit()
    return {"ok": True}


@app.get("/api/users")
def list_users(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """兼容旧接口：仅返回公开的 id / 名称 / 用户名（不含邮箱与密码信息）。"""
    return {
        "users": [
            {"id": u.id, "name": u.name, "username": u.username}
            for u in db.query(User).order_by(User.id).all()
        ]
    }


# --------------------------------------------------------------------------- #
# 课程创建 / 列表 / 详情 / 删除 / 重编排
# --------------------------------------------------------------------------- #
@app.post("/api/courses")
async def create_course(
    title: str = Form(...),
    goal: str = Form(""),
    depth: str = Form("apply"),
    time_budget_minutes: int = Form(240),
    focus_topics: str = Form(""),
    preferences: str = Form(""),
    user: User = Depends(get_current_user),
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    payload_files: List[dict] = []
    for f in files:
        content = await f.read()
        if content:
            payload_files.append({"filename": f.filename or "document.txt", "content": content})
    if not payload_files:
        raise HTTPException(status_code=400, detail="请至少上传一份非空的课程资料（支持 .md/.txt/.pdf/.docx）")

    prefs: Dict[str, Any] = {}
    if preferences and preferences.strip():
        try:
            parsed = json.loads(preferences)
            if isinstance(parsed, dict):
                prefs.update(parsed)
        except Exception:
            prefs["raw"] = preferences
    focus = _clean_focus(focus_topics) or _clean_focus(prefs.get("focus_topics"))
    if focus:
        prefs["focus_topics"] = focus
    if not title.strip():
        raise HTTPException(status_code=400, detail="课程标题不能为空")
    if int(time_budget_minutes) < 15:
        raise HTTPException(status_code=400, detail="时间预算过短（至少 15 分钟）")

    try:
        course = build_course_from_files(
            db, int(user.id), title.strip(), goal, depth, int(time_budget_minutes), prefs, payload_files
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"课程构建失败：{type(exc).__name__}: {exc}")
    return course_detail(db, course)


@app.post("/api/courses/from-samples")
def create_course_from_samples(
    req: CourseFromSamplesRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    names = req.sample_files
    paths = sample_paths(names)
    if names:
        found = {p.name for p in paths}
        missing = [n for n in names if n not in found and not any(p.stem == n for p in paths)]
        if missing:
            raise HTTPException(status_code=400, detail=f"样例资料不存在：{', '.join(missing)}")
    elif not paths:
        raise HTTPException(status_code=400, detail="没有可用的内置样例资料")
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="课程标题不能为空")
    prefs = dict(req.preferences or {})
    focus = _clean_focus(req.focus_topics) or _clean_focus(prefs.get("focus_topics"))
    if focus:
        prefs["focus_topics"] = focus
    files = [{"filename": p.name, "content": p.read_bytes()} for p in paths]
    try:
        course = build_course_from_files(
            db, int(user.id), req.title.strip(), req.goal, req.depth,
            max(15, int(req.time_budget_minutes)), prefs, files,
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    return course_detail(db, course)


@app.get("/api/courses")
def list_courses(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Course)
        .filter(Course.user_id == user.id)
        .order_by(Course.id.desc())
        .all()
    )
    now = utcnow()
    return {"courses": [course_summary(db, c, now) for c in rows]}


@app.get("/api/courses/{course_id}")
def get_course(course_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    course = _get_course(db, course_id, user)
    return course_detail(db, course)


@app.delete("/api/courses/{course_id}")
def delete_course(course_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    course = _get_course(db, course_id, user)
    _delete_course_rows(db, course_id)
    db.commit()
    return {"deleted": True, "course_id": course_id, "title": course.title}


@app.post("/api/courses/{course_id}/replan")
def replan_course(
    course_id: int,
    req: ReplanRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """调整目标/深度/预算/偏好后重新编译课程（保留任务完成状态按单元-层级匹配）。"""
    course = _get_course(db, course_id, user)
    normalized_depth: Optional[str] = None
    if req.depth is not None:
        try:
            normalized_depth = normalize_depth(req.depth)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if req.time_budget_minutes is not None and int(req.time_budget_minutes) < 15:
        raise HTTPException(status_code=400, detail="时间预算过短（至少 15 分钟）")
    old_tasks = db.query(CourseTask).filter(CourseTask.course_id == course.id).all()
    status_by_key = {(t.unit_id, t.level): t.status for t in old_tasks if t.status in {"completed", "in_progress"}}
    if req.goal is not None:
        course.goal = req.goal
    if normalized_depth is not None:
        course.depth = normalized_depth
    if req.time_budget_minutes is not None:
        course.time_budget_minutes = max(15, int(req.time_budget_minutes))
    if req.preferences is not None:
        prefs = dict(course.preferences or {})
        prefs.update(req.preferences or {})
        if req.focus_topics is not None:
            prefs["focus_topics"] = _clean_focus(req.focus_topics)
        course.preferences = prefs
    elif req.focus_topics is not None:
        prefs = dict(course.preferences or {})
        prefs["focus_topics"] = _clean_focus(req.focus_topics)
        course.preferences = prefs
    # 重新编译会重建任务：清理旧题目并解除干预记录的旧任务引用（事件历史保留）
    db.query(Assessment).filter(Assessment.course_id == course.id).delete(synchronize_session=False)
    db.query(TeachingIntervention).filter(TeachingIntervention.course_id == course.id).update(
        {TeachingIntervention.task_id: None}, synchronize_session=False
    )
    try:
        report = compile_course(db, course)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    # 复位已完成/进行中状态（按 单元-层级）
    new_tasks = db.query(CourseTask).filter(CourseTask.course_id == course.id).all()
    for t in new_tasks:
        st = status_by_key.get((t.unit_id, t.level))
        if st:
            t.status = st
    db.commit()
    detail = course_detail(db, course)
    detail["replan_report"] = report
    return detail


# --------------------------------------------------------------------------- #
# 知识图谱 / 任务
# --------------------------------------------------------------------------- #
@app.get("/api/courses/{course_id}/graph")
def get_graph(course_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    course = _get_course(db, course_id, user)
    return graph_view(db, course)


@app.get("/api/courses/{course_id}/tasks/{task_id}")
def get_task(
    course_id: int,
    task_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = _get_course(db, course_id, user)
    task = db.get(CourseTask, task_id)
    if task is None or task.course_id != course.id:
        raise HTTPException(status_code=404, detail="教学任务不存在")
    data = task_detail_view(db, course, task)
    rec = recommendation_for_task(db, course, task)
    data["recommendation"] = rec
    return data


@app.get("/api/courses/{course_id}/tasks/{task_id}/diagnosis")
def get_task_diagnosis(
    course_id: int,
    task_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """基于先修图谱与长期记忆的多跳根因诊断（规则排序 + 可选 LLM 摘要）。"""
    course = _get_course(db, course_id, user)
    task = db.get(CourseTask, task_id)
    if task is None or task.course_id != course.id:
        raise HTTPException(status_code=404, detail="教学任务不存在")
    try:
        return diagnose_task(db, course, task, llm=get_llm())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/courses/{course_id}/tasks/{task_id}/material")
def get_material(
    course_id: int,
    task_id: int,
    action: Optional[str] = Query(default=None, description="指定教学动作，缺省时由调度器决定"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = _get_course(db, course_id, user)
    if action:
        action = action.upper().strip()
        if action not in ACTION_ZH:
            raise HTTPException(status_code=400, detail=f"未知教学动作：{action}")
    try:
        material = serve_material(db, course, task_id, action=action, llm=get_llm())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    db.commit()
    return material


@app.get("/api/courses/{course_id}/tasks/{task_id}/reading")
def get_reading(
    course_id: int,
    task_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """V2.3 原文优先：返回单元对应教材原文段落（多教材分来源）、术语与离线辅助要点（不调用 LLM）。"""
    course = _get_course(db, course_id, user)
    try:
        reading = serve_reading(db, course, task_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    db.commit()
    return reading


@app.post("/api/courses/{course_id}/tasks/{task_id}/explain")
def post_explain(
    course_id: int,
    task_id: int,
    req: ExplainRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """V2.3 按需精讲：整节 / 段落 / 选中片段；未启用 LLM 时回退离线结构化导读。不直接更新掌握度。"""
    course = _get_course(db, course_id, user)
    task = db.get(CourseTask, task_id)
    if task is None or task.course_id != course.id:
        raise HTTPException(status_code=404, detail="教学任务不存在")
    try:
        result = explain_reading(
            db, course, task_id,
            mode=req.mode, selection=req.selection, chunk_id=req.source_chunk_id,
            paragraph_index=req.paragraph_index, llm=get_llm(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return result


@app.post("/api/courses/{course_id}/tasks/{task_id}/question")
def post_question(
    course_id: int,
    task_id: int,
    purpose: str = Query(default="practice"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = _get_course(db, course_id, user)
    try:
        question = create_question(db, course, task_id, llm=get_llm(), purpose=purpose)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    db.commit()
    return question


@app.post("/api/courses/{course_id}/tasks/{task_id}/answer")
def post_answer(
    course_id: int,
    task_id: int,
    req: AnswerRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = _get_course(db, course_id, user)
    if not req.response or not req.response.strip():
        raise HTTPException(status_code=400, detail="请填写作答内容")
    try:
        result = submit_answer(db, course, task_id, req.question_id, req.response, llm=get_llm())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return result


# --------------------------------------------------------------------------- #
# 智能课堂：推荐 / 问答 / 学习中心
# --------------------------------------------------------------------------- #
@app.get("/api/courses/{course_id}/next")
def get_next(course_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    course = _get_course(db, course_id, user)
    now = utcnow()
    nxt = next_recommendation(db, course, now)
    return {
        "recommendation": nxt,
        "weak_points": weak_points(db, course, now)[:6],
    }


@app.post("/api/courses/{course_id}/ask")
def ask(
    course_id: int,
    req: AskRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = _get_course(db, course_id, user)
    question = (req.question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="问题不能为空")
    result = answer_question(db, course, question, llm=get_llm())
    db.commit()
    return result


@app.get("/api/courses/{course_id}/learning-center")
def get_learning_center(course_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    course = _get_course(db, course_id, user)
    return learning_center(db, course)


# --------------------------------------------------------------------------- #
# 记忆管理
# --------------------------------------------------------------------------- #
@app.get("/api/courses/{course_id}/memory")
def get_memory(course_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    course = _get_course(db, course_id, user)
    return memory_view(db, course)


@app.get("/api/courses/{course_id}/memory/events")
def get_memory_events(
    course_id: int,
    event_type: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = _get_course(db, course_id, user)
    q = db.query(LearningEvent).filter(
        LearningEvent.user_id == course.user_id, LearningEvent.course_id == course.id
    )
    if event_type:
        q = q.filter(LearningEvent.event_type == event_type)
    total = q.count()
    rows = q.order_by(LearningEvent.id.desc()).offset(offset).limit(limit).all()
    types = [
        {"event_type": t, "count": c}
        for t, c in db.query(LearningEvent.event_type, func.count(LearningEvent.id))
        .filter(LearningEvent.course_id == course.id)
        .group_by(LearningEvent.event_type)
        .order_by(func.count(LearningEvent.id).desc())
        .all()
    ]
    return {"total": total, "event_types": types, "events": [event_view(e) for e in rows]}


@app.post("/api/courses/{course_id}/memory/correct")
def post_memory_correct(
    course_id: int,
    req: CorrectMemoryRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = _get_course(db, course_id, user)
    unit = db.get(KnowledgeUnit, req.unit_id)
    if unit is None or unit.course_id != course.id:
        raise HTTPException(status_code=404, detail="知识单元不存在")
    if req.dimension not in DIMENSIONS:
        raise HTTPException(status_code=400, detail=f"无效能力维度：{req.dimension}")
    if not (0.0 <= float(req.mastery) <= 1.0):
        raise HTTPException(status_code=400, detail="掌握度必须在 0 到 1 之间")
    source = (req.source or "teacher").lower().strip()
    if source not in {"teacher", "student", "self"}:
        raise HTTPException(status_code=400, detail="无效修正来源：应为 teacher 或 student")
    res = correct_state(
        db, course.user_id, course.id, req.unit_id, req.dimension, float(req.mastery),
        req.reason or "人工修正", source="student" if source == "self" else source,
    )
    db.commit()
    return {
        "ok": True,
        "unit_id": req.unit_id,
        "dimension": req.dimension,
        "mastery": round(float(res["state"].mastery), 4),
        "confidence": round(float(res["state"].confidence or 0.0), 4),
        "source": res["claim"].meta.get("source", source),
        "claim_id": res["claim"].id,
        "claim_version": res["claim"].version,
        "event_id": res["event"].id,
    }


@app.post("/api/courses/{course_id}/memory/forget")
def post_memory_forget(
    course_id: int,
    req: ForgetMemoryRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = _get_course(db, course_id, user)
    unit = db.get(KnowledgeUnit, req.unit_id)
    if unit is None or unit.course_id != course.id:
        raise HTTPException(status_code=404, detail="知识单元不存在")
    res = forget_state(db, course.user_id, course.id, req.unit_id, dimension=req.dimension or None)
    db.commit()
    return {"ok": True, "unit_id": req.unit_id, "dimension": req.dimension, "removed": res["removed"], "event_id": res["event"].id}


@app.get("/api/courses/{course_id}/interventions")
def get_interventions(
    course_id: int,
    limit: int = 50,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    course = _get_course(db, course_id, user)
    rows = (
        db.query(TeachingIntervention)
        .filter(TeachingIntervention.course_id == course.id)
        .order_by(TeachingIntervention.id.desc())
        .limit(min(200, max(1, limit)))
        .all()
    )
    return {
        "interventions": [
            {
                "id": i.id, "action": i.action, "action_zh": ACTION_ZH.get(i.action, i.action),
                "task_id": i.task_id, "unit_id": i.unit_id, "rationale": i.rationale,
                "meta": i.meta or {}, "created_at": i.created_at.isoformat() if i.created_at else None,
            }
            for i in rows
        ]
    }


# --------------------------------------------------------------------------- #
# 演示数据
# --------------------------------------------------------------------------- #
@app.post("/api/demo/seed")
def seed_demo(
    req: SeedDemoRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """为当前登录账号创建（或复用）带模拟学习历史的演示课程；账号之间互不影响。"""
    seed = seed_demo_course(db, user_id=int(user.id), force=bool(req.force))
    db.commit()
    course = _get_course(db, seed["course_id"], user)
    detail = course_detail(db, course)
    detail["seed"] = {"created": seed.get("created"), "simulated_answers": seed.get("simulation", 0)}
    return detail
