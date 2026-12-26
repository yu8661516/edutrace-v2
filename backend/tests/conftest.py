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

from edutrace.db import SessionLocal, engine, init_db  # noqa: E402
from edutrace.models import Base  # noqa: E402

SAMPLE_DIR = ROOT / "sample_data"


def reset_db() -> None:
    init_db()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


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
def client():
    from fastapi.testclient import TestClient

    from edutrace.api.app import app

    reset_db()
    with TestClient(app) as c:
        yield c
