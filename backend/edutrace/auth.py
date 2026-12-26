"""轻量账号与会话认证（标准库实现，无额外依赖）。

- 密码：PBKDF2-HMAC-SHA256 + 随机盐，常量时间比较；
- 会话：随机 Bearer Token，数据库仅保存 SHA-256 摘要，可过期与撤销；
- 数据隔离：所有课程/记忆/事件接口按当前用户校验归属（见 api/app.py）。
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import timedelta
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from .models import AuthSession, User, utcnow

USERNAME_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{3,24}$")
PBKDF2_ITERATIONS = 120_000
SESSION_TTL_DAYS = 30

DEMO_USER_ID = 1
DEMO_USERNAME = "demo"
DEMO_PASSWORD = "edutrace2026"
DEMO_DISPLAY_NAME = "演示学习者"


def normalize_username(raw: Optional[str]) -> str:
    return (raw or "").strip().lower()


def validate_username(raw: Optional[str]) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("用户名不能为空")
    cleaned = raw.strip()
    if not USERNAME_RE.match(cleaned):
        raise ValueError("用户名需为 3–24 位中英文、数字、下划线或连字符")
    return cleaned.lower()


def validate_password(raw: Optional[str]) -> str:
    if not isinstance(raw, str) or len(raw) < 6:
        raise ValueError("密码至少 6 位")
    if len(raw) > 128:
        raise ValueError("密码不能超过 128 位")
    return raw


def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: Optional[str]) -> bool:
    if not stored or not isinstance(stored, str):
        return False
    try:
        algo, iter_s, salt_hex, digest_hex = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(session: Session, user_id: int, *, ttl_days: int = SESSION_TTL_DAYS) -> Tuple[str, AuthSession]:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    row = AuthSession(
        user_id=user_id,
        token_hash=_token_digest(token),
        created_at=now,
        expires_at=now + timedelta(days=ttl_days),
        last_used_at=now,
    )
    session.add(row)
    session.flush()
    return token, row


def user_for_token(session: Session, token: Optional[str]) -> Optional[User]:
    if not token:
        return None
    row = session.query(AuthSession).filter(AuthSession.token_hash == _token_digest(token)).first()
    if row is None:
        return None
    now = utcnow()
    if row.expires_at and row.expires_at < now:
        session.delete(row)
        session.flush()
        return None
    return session.get(User, row.user_id)


def revoke_token(session: Session, token: Optional[str]) -> bool:
    if not token:
        return False
    row = session.query(AuthSession).filter(AuthSession.token_hash == _token_digest(token)).first()
    if row is None:
        return False
    session.delete(row)
    session.flush()
    return True


def user_public(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "name": user.name,
        "email": user.email,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def ensure_demo_account(session: Session) -> User:
    """确保存在演示账号（id=1），并接管旧版无用户名/密码的演示学习者数据。"""
    user = session.get(User, DEMO_USER_ID)
    if user is None:
        # 如果 id=1 已被其他用户占用（极少见），退回到按用户名查找
        existing = session.query(User).filter(User.username == DEMO_USERNAME).first()
        if existing is not None:
            return existing
        user = User(id=DEMO_USER_ID, name=DEMO_DISPLAY_NAME, username=DEMO_USERNAME, password_hash=hash_password(DEMO_PASSWORD))
        session.add(user)
        session.flush()
        return user
    if not user.username and not user.password_hash:
        taken = session.query(User).filter(User.username == DEMO_USERNAME, User.id != DEMO_USER_ID).first()
        if taken is None:
            user.username = DEMO_USERNAME
            user.password_hash = hash_password(DEMO_PASSWORD)
            if not user.name or user.name == "学习者":
                user.name = DEMO_DISPLAY_NAME
            session.add(user)
            session.flush()
    elif user.username == DEMO_USERNAME and (not user.name or user.name == "学习者"):
        user.name = DEMO_DISPLAY_NAME
        session.add(user)
        session.flush()
    return user
