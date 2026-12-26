"""pytest 公共夹具：隔离的临时数据库，强制离线规则引擎。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # backend/
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("EDUTRACE_DATA_DIR", tempfile.mkdtemp(prefix="edutrace_test_"))
os.environ["EDUTRACE_LLM_PROVIDER"] = "heuristic"
for _key in ("EDUTRACE_LLM_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"):
    os.environ.pop(_key, None)

import pytest  # noqa: E402

from edutrace.config import UPLOAD_DIR  # noqa: E402
from edutrace.db import SessionLocal, engine, init_db  # noqa: E402
from edutrace.models import Base  # noqa: E402

SAMPLE_DIR = ROOT / "sample_data"


def reset_db() -> None:
    init_db()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    # 同时在用例间清理上传目录，避免上一用例的课程 id 对应文件与当前用例冲突
    import shutil

    shutil.rmtree(UPLOAD_DIR, ignore_errors=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


@pytest.fixture()
def db():
    reset_db()
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def samples():
    def _read(*names: str):
        base = ["教材A_数据结构理论.md", "教材B_数据结构实践.md", "教材C_数据结构进阶.md"]
        chosen = names or base
        out = []
        for n in chosen:
            p = SAMPLE_DIR / n
            out.append({"filename": p.name, "content": p.read_bytes()})
        return out

    return _read


@pytest.fixture()
def anon_client():
    """未登录的 API 客户端（用于认证/权限测试）。"""
    from fastapi.testclient import TestClient

    from edutrace.api.app import app

    reset_db()
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def client(anon_client):
    """已登录的 API 客户端：注册独立测试账号并自动携带 Bearer Token。"""
    r = anon_client.post(
        "/api/auth/register",
        json={"username": "pytest_user", "password": "pytest123", "name": "测试学习者"},
    )
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    anon_client.headers.update({"Authorization": f"Bearer {token}"})
    return anon_client
