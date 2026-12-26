"""本地启动脚本：python run.py [--host 127.0.0.1] [--port 8000] [--seed-demo]"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import uvicorn  # noqa: E402

from edutrace.config import DATA_DIR  # noqa: E402
from edutrace.db import SessionLocal, init_db  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="EduTrace backend server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--seed-demo", action="store_true", help="启动前生成演示课程与模拟学习历史")
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()

    init_db()
    if args.seed_demo:
        from edutrace.seed_demo import seed_demo_course

        session = SessionLocal()
        try:
            result = seed_demo_course(session, user_id=1)
            session.commit()
            print(f"[EduTrace] demo course id={result['course_id']} created={result['created']}")
        finally:
            session.close()

    print(f"[EduTrace] data dir: {DATA_DIR}")
    uvicorn.run(
        "edutrace.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        app_dir=str(BACKEND_DIR),
    )


if __name__ == "__main__":
    main()
