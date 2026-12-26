"""评测用临时 SQLite 会话管理（不触碰主数据库）。"""
from __future__ import annotations

import gc
import shutil
import tempfile
import time
from pathlib import Path
from typing import Tuple

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from ..models import Base


def make_eval_session(prefix: str) -> Tuple[Session, object, Path]:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    engine = create_engine("sqlite:///" + (tmp / "eval.db").as_posix(), future=True)
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True)()
    return session, engine, tmp


def close_eval_session(session: Session, engine, tmp: Path) -> None:
    try:
        session.close()
    finally:
        try:
            engine.dispose()
        finally:
            gc.collect()
            # Windows 下 SQLite 文件句柄释放可能有短暂延迟，重试数次后忽略
            for _ in range(5):
                shutil.rmtree(tmp, ignore_errors=True)
                if not tmp.exists():
                    break
                time.sleep(0.1)
