"""EduTrace V2 后端全链路功能检验（独立临时数据目录 + 独立端口 8012）。

运行：python -X utf8 backend/full_check.py
结果：docs/e2e_check_results.json（退出码 0 表示全部断言通过）。

覆盖：基础/元数据/样例、四类上传格式（MD/TXT/PDF/DOCX）+ 校验错误、
样例课程构建、图谱与来源、重编排、调度与材料/题目/评分/记忆更新、
三条冲突路径（低→高确认、高→低误报恢复、高→低确认）、应用层级题评分、
问答、学习中心、记忆审计/修正/遗忘、跨课程迁移、演示种子（复习与诊断优先级）、
删除级联、数据库一致性审计。
"""
from __future__ import annotations

import io
import json
import mimetypes
import os
import re as _re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8012
BASE = f"http://127.0.0.1:{PORT}"
TMP_ROOT = Path(tempfile.gettempdir()) / "opencode"
TMP_ROOT.mkdir(parents=True, exist_ok=True)
DATA_DIR = TMP_ROOT / "e2e_api_data"
DB_PATH = DATA_DIR / "edutrace.db"
SAMPLE_DIR = ROOT / "backend" / "sample_data"

RESULTS = []
AUTH_TOKEN = None
MAIN_UID = None


def check(name, cond, detail=""):
    ok = bool(cond)
    RESULTS.append({"name": name, "ok": ok, "detail": None if ok else str(detail)[:600]})
    text = f"PASS  {name}" if ok else f"FAIL  {name}  :: {str(detail)[:600]}"
    print(text, flush=True)
    return ok


def section(title):
    print(f"\n=== {title} ===", flush=True)


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def req(method, path, body=None, headers=None, timeout=60, token=None, auth=True):
    url = BASE + path
    hdrs = dict(headers or {})
    if "Authorization" not in hdrs:
        tok = token if token is not None else (AUTH_TOKEN if auth else None)
        if tok:
            hdrs["Authorization"] = f"Bearer {tok}"
    data = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
    r = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            raw = json.loads(raw)
        except Exception:
            pass
        return e.code, raw


def register_user(username, name, password="e2e-pass-123"):
    """在 E2E 临时库中注册独立账号，返回 {token, user}。"""
    st, data = req("POST", "/api/auth/register", {"username": username, "password": password, "name": name}, auth=False)
    if st != 200 or not isinstance(data, dict) or not data.get("token"):
        raise RuntimeError(f"register_user failed: {st} {data}")
    return data


def multipart(fields, files):
    boundary = "----EduTraceE2E" + uuid.uuid4().hex
    buf = io.BytesIO()
    for k, v in fields.items():
        buf.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n".encode("utf-8"))
        buf.write(str(v).encode("utf-8"))
        buf.write(b"\r\n")
    for field, filename, content in files:
        ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        buf.write(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n".encode("utf-8")
        )
        buf.write(content)
        buf.write(b"\r\n")
    buf.write(f"--{boundary}--\r\n".encode("utf-8"))
    return buf.getvalue(), {"Content-Type": f"multipart/form-data; boundary={boundary}"}


def q(sql, args=()):
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def wait_health(timeout=45):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
                pass
            st, data = req("GET", "/api/health", timeout=3)
            if st == 200 and isinstance(data, dict) and data.get("status") == "ok":
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


# --------------------------------------------------------------------------- #
# File generation for upload format tests
# --------------------------------------------------------------------------- #
def make_pdf_bytes() -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    y = 70

    def w(text, size, gap):
        nonlocal y
        page.insert_text((60, y), text, fontname="china-s", fontsize=size, color=(0, 0, 0))
        y += gap

    w("数据结构与算法讲义（PDF）", 24, 55)
    w("第1章 线性结构", 24, 48)
    w("1.1 栈与队列", 15, 30)
    w("定义：栈是一种只允许在一端进行插入和删除操作的线性表，遵循后进先出的原则。", 11, 22)
    w("核心概念：**后进先出**：最后入栈的元素最先出栈，这是栈最本质的操作约束。", 11, 22)
    w("核心方法：**入栈**：把新元素放到栈顶，时间复杂度为 O(1)。", 11, 22)
    w("先修知识：线性表", 11, 34)
    w("1.2 队列", 15, 30)
    w("定义：队列是一种只允许在表的一端插入、在另一端删除的线性表，遵循先进先出的原则。", 11, 22)
    w("核心方法：**入队**：在队尾插入一个新元素，时间复杂度为 O(1)。", 11, 22)
    w("先修知识：线性表", 11, 22)
    return doc.tobytes()


def make_docx_bytes() -> bytes:
    import docx

    d = docx.Document()
    d.add_heading("操作系统原理讲义（DOCX）", level=1)
    d.add_heading("第1章 进程管理", level=2)
    d.add_heading("1.1 进程调度", level=3)
    d.add_paragraph("定义：进程调度是操作系统按照某种策略从就绪队列中选择一个进程占用处理器的过程。")
    d.add_paragraph("核心概念：**时间片**：允许进程连续执行的最长时间单位，是轮转调度的基本参数。")
    d.add_paragraph("核心方法：**轮转调度**：按时间片轮流让就绪进程运行，保证交互式任务的响应时间。")
    d.add_heading("1.2 死锁", level=3)
    d.add_paragraph("定义：死锁是指多个进程因互相等待对方持有的资源而都无法继续执行的僵持状态。")
    d.add_paragraph("先修知识：进程调度")
    d.add_paragraph("常见误区：**死锁只发生在单处理器系统**：多处理器系统同样可能因资源竞争发生死锁。")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def content_for(answer: dict, unit_title: str = "", rich: bool = True) -> str:
    if not isinstance(answer, dict):
        return "无法作答"
    if answer.get("key"):
        return str(answer["key"])
    if answer.get("accepted"):
        return str(answer["accepted"][0])
    if answer.get("value") is not None:
        return str(answer["value"])
    if answer.get("text"):
        return str(answer["text"])
    if answer.get("reference"):
        base = str(answer["reference"])
        if not rich:
            return base
        return f"{unit_title}：{base} 例如在一个具体应用场景中，首先明确适用条件与步骤，然后说明其优势与局限，并联系先修知识进行比较与权衡。"
    return "无法作答"


def answer_for_question(qid: int, unit_title: str = "", rich: bool = True) -> str:
    rows = q("SELECT answer FROM assessments WHERE id=?", (qid,))
    if not rows:
        return "无法作答"
    ans = json.loads(rows[0]["answer"] or "{}")
    return content_for(ans, unit_title, rich)


def wrong_for_question(qid: int) -> str:
    rows = q("SELECT answer FROM assessments WHERE id=?", (qid,))
    ans = json.loads(rows[0]["answer"] or "{}") if rows else {}
    return "Z" if ans.get("key") else "完全错误的答案内容"


def _is_json(text):
    try:
        json.loads(text)
        return True
    except Exception:
        return False


def main():
    global AUTH_TOKEN, MAIN_UID
    if DATA_DIR.exists():
        shutil.rmtree(DATA_DIR, ignore_errors=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    for k in list(env):
        if k.startswith("EDUTRACE_LLM") or k in {"OPENAI_API_KEY", "DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"}:
            env.pop(k, None)
    env["EDUTRACE_DATA_DIR"] = str(DATA_DIR)
    env["EDUTRACE_LLM_PROVIDER"] = "heuristic"
    env["PYTHONIOENCODING"] = "utf-8"

    server_log = open(TMP_ROOT / "e2e_api_server.log", "wb")
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", str(ROOT / "backend" / "run.py"), "--port", str(PORT)],
        cwd=str(ROOT), env=env, stdout=server_log, stderr=subprocess.STDOUT,
    )
    try:
        if not wait_health():
            print("SERVER FAILED TO START; log tail:")
            server_log.flush()
            print((TMP_ROOT / "e2e_api_server.log").read_text(encoding="utf-8", errors="replace")[-3000:])
            return 2

        # ================================================================== #
        section("A. 基础 / 元数据 / 样例 / 初始状态")
        # ================================================================== #
        st, health = req("GET", "/api/health")
        check("A1 /api/health 200 且 status=ok", st == 200 and health.get("status") == "ok", health)
        check("A2 version=2.0.0", health.get("version") == "2.0.0", health.get("version"))
        check("A3 默认离线规则模式 heuristic / enabled=false",
              health.get("llm", {}).get("mode") == "heuristic" and health["llm"].get("enabled") is False, health.get("llm"))
        check("A4 维度=4 深度=3 教学动作=12",
              len(health.get("dimensions", [])) == 4 and len(health.get("depths", [])) == 3 and len(health.get("actions", {})) == 12,
              {"dims": len(health.get("dimensions", [])), "depths": len(health.get("depths", [])), "actions": len(health.get("actions", {}))})
        check("A5 初始课程数 0、样例数=4", health.get("course_count") == 0 and health.get("sample_count") == 4, health.get("sample_count"))
        st, meta = req("GET", "/api/meta")
        check("A6 /api/meta 与 health 一致", st == 200 and meta.get("status") == "ok" and meta.get("sample_count") == health.get("sample_count"))
        st, samples = req("GET", "/api/samples")
        names = [s["filename"] for s in samples.get("samples", [])]
        check("A7 /api/samples 返回 4 份样例且含跨学科样本（经济学）", st == 200 and len(names) == 4 and any("经济学" in n for n in names), names)
        main_auth = register_user("e2e_main", "E2E 主测试用户")
        AUTH_TOKEN = main_auth["token"]
        MAIN_UID = main_auth["user"]["id"]
        check("A7b 新账号注册成功：返回 Bearer Token 与用户信息，成为当前登录用户",
              len(AUTH_TOKEN) >= 32 and MAIN_UID >= 2 and main_auth["user"].get("username") == "e2e_main",
              {"uid": MAIN_UID, "username": main_auth["user"].get("username")})
        st, users = req("GET", "/api/users")
        check("A8 /api/users 含演示学习者 #1", st == 200 and any(u["id"] == 1 for u in users.get("users", [])), users)
        st, empty = req("GET", "/api/courses")
        check("A9 初始 /api/courses 列表为空", st == 200 and empty.get("courses") == [], empty)
        st, e404 = req("GET", "/api/courses/999")
        check("A10 不存在课程详情 → 404", st == 404, (st, e404))
        st, e404b = req("GET", "/api/courses/999/graph")
        check("A11 不存在课程图谱 → 404", st == 404, (st, e404b))

        # ================================================================== #
        section("B. 资料上传（MD/TXT/PDF/DOCX）与参数校验")
        # ================================================================== #
        md_content = (SAMPLE_DIR / "教材D_经济学原理.md").read_bytes()
        body, hdr = multipart(
            {"title": "上传-经济学讲义", "goal": "掌握机会成本、供给与需求、弹性与市场失灵", "depth": "understand",
             "time_budget_minutes": "180", "focus_topics": "机会成本,供给与需求,弹性,市场失灵"},
            [("files", "经济学讲义_上传.md", md_content)],
        )
        st, c_md = req("POST", "/api/courses", body=body, headers=hdr)
        check("B1 multipart 上传 Markdown 创建成功", st == 200 and c_md.get("status") == "ready" and c_md.get("task_count", 0) > 0, (st, str(c_md)[:400]))
        doc0 = (c_md.get("documents") or [{}])[0] if st == 200 else {}
        check("B1b MD 文档类型识别与单元抽取（经济学示例，学科无关）",
              st == 200 and doc0.get("doc_type") == "md" and c_md.get("unit_count", 0) >= 3 and c_md.get("extraction_mode") == "heuristic",
              {"doc_type": doc0.get("doc_type"), "units": c_md.get("unit_count") if st == 200 else None})
        md_course_id = c_md.get("id") if st == 200 else None

        txt = (
            "第1章 计算机网络基础\n"
            "1.1 网络协议\n"
            "定义：网络协议是通信双方为了交换数据而共同遵守的规则和约定，规定了报文格式与交互顺序。\n"
            "核心概念：**语法**：规定数据与控制信息的格式与编码方式。\n"
            "核心概念：**语义**：规定需要发出何种控制信息以及完成何种动作。\n"
            "1.2 分层结构\n"
            "定义：分层结构是将复杂的网络通信问题分解为若干层，每层利用下层提供的服务并向上一层提供服务。\n"
            "先修知识：网络协议\n"
        ).encode("utf-8")
        body, hdr = multipart(
            {"title": "上传-TXT 网络基础", "goal": "理解网络协议与分层", "depth": "understand", "time_budget_minutes": "120"},
            [("files", "网络基础.txt", txt)],
        )
        st, c_txt = req("POST", "/api/courses", body=body, headers=hdr)
        check("B2 上传 TXT 创建成功且抽取单元",
              st == 200 and (c_txt.get("documents") or [{}])[0].get("doc_type") == "txt" and c_txt.get("unit_count", 0) >= 2, (st, str(c_txt)[:400]))

        try:
            pdf_bytes, pdf_err = make_pdf_bytes(), ""
        except Exception as exc:  # noqa: BLE001
            pdf_bytes, pdf_err = b"", f"{type(exc).__name__}: {exc}"
        if pdf_bytes:
            body, hdr = multipart(
                {"title": "上传-PDF 数据结构", "goal": "掌握栈与队列", "depth": "understand", "time_budget_minutes": "120"},
                [("files", "数据结构讲义.pdf", pdf_bytes)],
            )
            st, c_pdf = req("POST", "/api/courses", body=body, headers=hdr)
            pdf_units = [u["title"] for u in c_pdf.get("units", [])] if st == 200 else []
            check("B3 上传 PDF 解析并抽取单元（保留页码）", st == 200 and (c_pdf.get("documents") or [{}])[0].get("doc_type") == "pdf"
                  and (c_pdf.get("documents") or [{}])[0].get("pages", 0) >= 1 and c_pdf.get("unit_count", 0) >= 2,
                  (st, pdf_err, str(c_pdf)[:300], pdf_units))
        else:
            check("B3 上传 PDF 解析并抽取单元（保留页码）", False, pdf_err)

        try:
            docx_bytes, docx_err = make_docx_bytes(), ""
        except Exception as exc:  # noqa: BLE001
            docx_bytes, docx_err = b"", f"{type(exc).__name__}: {exc}"
        if docx_bytes:
            body, hdr = multipart(
                {"title": "上传-DOCX 操作系统", "goal": "理解进程调度与死锁", "depth": "apply", "time_budget_minutes": "150"},
                [("files", "操作系统讲义.docx", docx_bytes)],
            )
            st, c_docx = req("POST", "/api/courses", body=body, headers=hdr)
            docx_units = [u["title"] for u in c_docx.get("units", [])] if st == 200 else []
            check("B4 上传 DOCX 解析并抽取单元", st == 200 and (c_docx.get("documents") or [{}])[0].get("doc_type") == "docx"
                  and c_docx.get("unit_count", 0) >= 2 and c_docx.get("task_count", 0) > 0,
                  (st, docx_err, str(c_docx)[:300], docx_units))
        else:
            check("B4 上传 DOCX 解析并抽取单元", False, docx_err)

        body, hdr = multipart({"title": "   ", "depth": "apply", "time_budget_minutes": "120"}, [("files", "a.md", md_content)])
        st, err = req("POST", "/api/courses", body=body, headers=hdr)
        check("B5 空白标题 → 400", st == 400 and "标题" in str(err), (st, err))
        body, hdr = multipart({"title": "预算过短", "depth": "apply", "time_budget_minutes": "5"}, [("files", "a.md", md_content)])
        st, err = req("POST", "/api/courses", body=body, headers=hdr)
        check("B6 预算过短（<15 分钟）→ 400", st == 400 and "预算" in str(err), (st, err))
        body, hdr = multipart({"title": "空文件", "depth": "apply", "time_budget_minutes": "120"}, [("files", "empty.md", b"")])
        st, err = req("POST", "/api/courses", body=body, headers=hdr)
        check("B7 空文件上传 → 400", st == 400, (st, err))
        st, err = req("POST", "/api/courses/from-samples", {"title": "x", "sample_files": ["不存在的教材.md"]})
        check("B8 不存在的样例 → 400", st == 400 and "样例" in str(err), (st, err))
        st, err = req("POST", "/api/courses/from-samples", {"title": "  ", "sample_files": ["教材A_数据结构理论.md"]})
        check("B9 样例课程空标题 → 400", st == 400, (st, err))

        # ================================================================== #
        section("C. 样例课程构建 / 图谱 / 课程编排")
        # ================================================================== #
        st, course = req("POST", "/api/courses/from-samples", {
            "title": "E2E 数据结构课程",
            "goal": "系统掌握查找、排序与哈希表并能应用",
            "depth": "apply",
            "time_budget_minutes": 320,
            "sample_files": ["教材A_数据结构理论.md", "教材B_数据结构实践.md", "教材C_数据结构进阶.md"],
            "focus_topics": ["查找", "排序", "哈希表"],
        })
        check("C1 样例课程（3 本教材）构建成功", st == 200 and course.get("status") == "ready", (st, str(course)[:500]))
        cid = course.get("id")
        check("C2 单元/文档/任务数量符合预期",
              course.get("document_count") == 3 and course.get("unit_count") == 17 and course.get("task_count", 0) >= 6,
              {"docs": course.get("document_count"), "units": course.get("unit_count"), "tasks": course.get("task_count")})
        report = course.get("compile_report") or {}
        check("C3 编译报告：目标覆盖 100%、先修违规 0、预算可行",
              report.get("coverage_rate") == 1.0 and not report.get("prerequisite_violations") and report.get("feasible") is True,
              {k: report.get(k) for k in ("coverage_rate", "prerequisite_violations", "feasible", "total_estimated_minutes")})
        gs = course.get("graph_stats") or {}
        check("C4 图谱规模：123 节点/133 边、合并 25 次节点、别名/关系融合",
              gs.get("nodes") == 123 and gs.get("edges") == 133 and gs.get("merged_nodes_total", 0) >= 20,
              {k: gs.get(k) for k in ("nodes", "edges", "merged_nodes_total", "aliases_merged_total", "relations_merged_total")})
        steps = [s.get("step") for s in course.get("steps", [])]
        check("C5 构建流水线步骤完整（ingest→units→compile→migrate）", all(x in steps for x in ("ingest", "units", "compile", "migrate")), steps)
        check("C6 未启用 LLM：llm.enabled=false、extraction_mode=heuristic",
              (course.get("llm") or {}).get("enabled") is False and course.get("extraction_mode") == "heuristic", course.get("llm"))
        mig = course.get("migration") or {}
        check("C7 跨课程迁移字段存在（inherited/diagnostic_required/skipped）",
              all(k in mig for k in ("inherited", "diagnostic_required", "skipped")), mig)

        st, graph = req("GET", f"/api/courses/{cid}/graph")
        nodes = graph.get("nodes", []) if st == 200 else []
        edges = graph.get("edges", []) if st == 200 else []
        node_ids = {n["id"] for n in nodes}
        check("C8 图谱查询：123 节点 / 133 边", st == 200 and len(nodes) == 123 and len(edges) == 133, (st, len(nodes), len(edges)))
        check("C9 所有边端点均指向存在的节点", all(e["source_id"] in node_ids and e["target_id"] in node_ids for e in edges),
              [e for e in edges if e["source_id"] not in node_ids or e["target_id"] not in node_ids][:2])
        hash_nodes = [n for n in nodes if n["name"] == "哈希表"]
        hnode = hash_nodes[0] if hash_nodes else {}
        check("C10 实体对齐：「哈希表」融合多本教材表述且保留别名/多来源",
              bool(hash_nodes) and len(hnode.get("sources", [])) >= 2 and len((hnode.get("meta") or {}).get("expressions", [])) >= 2
              and "散列表" in (hnode.get("aliases") or []),
              {"sources": len(hnode.get("sources", [])), "aliases": hnode.get("aliases"),
               "expr": len((hnode.get("meta") or {}).get("expressions", []))})
        unit_nodes = [n for n in nodes if n.get("is_learning_unit")]
        check("C11 17 个知识单元节点全部带来源", len(unit_nodes) == 17 and all(len(n.get("sources", [])) >= 1 for n in unit_nodes),
              {"unit_nodes": len(unit_nodes), "no_source": [n["name"] for n in unit_nodes if not n.get("sources")]})
        st, detail = req("GET", f"/api/courses/{cid}")
        tasks = detail.get("tasks", [])
        units = detail.get("units", [])
        check("C12 课程详情含 17 单元与任务/依赖/编译报告",
              st == 200 and len(units) == 17 and len(tasks) == course.get("task_count") and detail.get("compile_report"),
              (st, len(units), len(tasks)))
        check("C13 任务分类/先修依赖信息完整",
              all(t.get("category") in {"core", "prerequisite", "extension"} for t in tasks)
              and all(isinstance(t.get("prerequisites"), list) for t in tasks)
              and any(len(t.get("prerequisites", [])) > 0 for t in tasks),
              {"cats": sorted({t.get("category") for t in tasks}), "with_prereq": sum(1 for t in tasks if t.get("prerequisites"))})

        # ================================================================== #
        section("D. 智能课堂：推荐 / 材料 / 题目 / 作答 / 记忆 / 冲突 / 问答")
        # ================================================================== #
        st, nx = req("GET", f"/api/courses/{cid}/next")
        rec = nx.get("recommendation", {}) if st == 200 else {}
        check("D1 下一步推荐：包含动作/理由/任务/优先级分量",
              st == 200 and rec.get("action") in health["actions"] and rec.get("rationale") and rec.get("task_id")
              and isinstance((rec.get("priority") or {}).get("components"), dict),
              {k: rec.get(k) for k in ("action", "task_id", "rationale")})
        check("D2 推荐附带薄弱点列表", isinstance(nx.get("weak_points"), list), type(nx.get("weak_points")))

        def pick_task(level, exclude_units=(), fresh=False):
            cons = [t for t in tasks if t.get("level") == level and t.get("unit_id") not in exclude_units]
            if fresh:
                cons = [t for t in cons if t.get("status") == "not_started"]
            if not cons:
                return None
            cons.sort(key=lambda t: (t.get("status") == "completed", t["order_index"]))
            return cons[0]

        def unit_title_of(task):
            return next((u["title"] for u in units if u["id"] == task["unit_id"]), "")

        def ask(task, correct, purpose="practice"):
            stq, qd = req("POST", f"/api/courses/{cid}/tasks/{task['id']}/question?purpose={purpose}")
            if not correct:
                resp = wrong_for_question(qd["id"])
            else:
                resp = answer_for_question(qd["id"], unit_title_of(task))
            sta, res = req("POST", f"/api/courses/{cid}/tasks/{task['id']}/answer", {"question_id": qd["id"], "response": resp})
            return qd, res

        t_und = pick_task("understand", fresh=True)
        check("D3 找到未开始的概念理解任务", t_und is not None, [t["title"] for t in tasks][:12])
        tid = t_und["id"]
        unit_title = unit_title_of(t_und)
        st, tdetail = req("GET", f"/api/courses/{cid}/tasks/{tid}")
        check("D4 任务详情包含单元描述/目标/来源引文/推荐动作",
              st == 200 and tdetail.get("unit", {}).get("description") and tdetail.get("unit", {}).get("source_refs")
              and tdetail.get("recommendation", {}).get("action"),
              (st, list(tdetail.keys())[:12] if isinstance(tdetail, dict) else tdetail))
        st, mat = req("GET", f"/api/courses/{cid}/tasks/{tid}/material")
        check("D5 默认教学材料：标题/讲解/要点/示例/引文/理由齐全",
              st == 200 and mat.get("title") and mat.get("explanation") and mat.get("key_points")
              and len(mat.get("citations", [])) >= 1 and mat.get("rationale") and mat.get("action"),
              {k: str(mat.get(k))[:60] for k in ("title", "action", "generated_by")} if isinstance(mat, dict) else mat)
        st, mat2 = req("GET", f"/api/courses/{cid}/tasks/{tid}/material")
        check("D6 相同状态重复请求材料命中缓存（generated_by=cache）",
              st == 200 and mat2.get("generated_by") == "cache", mat2.get("generated_by") if isinstance(mat2, dict) else mat2)
        st, mat_ex = req("GET", f"/api/courses/{cid}/tasks/{tid}/material?action=EXPLAIN")
        check("D7 指定教学动作 EXPLAIN 生成材料",
              st == 200 and mat_ex.get("action") == "EXPLAIN" and "讲解" in mat_ex.get("action_zh", ""),
              (st, mat_ex.get("action") if isinstance(mat_ex, dict) else mat_ex))
        st, mat_bad = req("GET", f"/api/courses/{cid}/tasks/{tid}/material?action=BOGUS")
        check("D8 非法教学动作 → 400", st == 400, (st, mat_bad))
        st, mat_404 = req("GET", f"/api/courses/{cid}/tasks/999999/material")
        check("D9 不存在任务的材料 → 404", st == 404, (st, mat_404))

        # ---------- 任务 A：错 → 对（low_to_high 打开）→ 对（确认） ----------
        q1, res_wrong = ask(t_und, correct=False)
        check("D10 生成练习题：题干/题型/质量门控通过",
              q1.get("id") and q1.get("prompt") and q1.get("question_type") in {"single_choice", "fill_blank", "short_answer", "numeric"}
              and (q1.get("quality") or {}).get("passed") is True, str(q1)[:300])
        ev_w = res_wrong.get("evaluation", {})
        mem_w = (res_wrong.get("memory_updates") or [{}])[0]
        check("D11 首次答错：判分 0 / incorrect / 反馈含引导",
              ev_w.get("score") == 0.0 and ev_w.get("result") == "incorrect" and ev_w.get("feedback"), ev_w)
        check("D12 首次答错：任务进入 in_progress、未完成",
              res_wrong.get("task_status") == "in_progress" and res_wrong.get("task_completed_now") is False,
              (res_wrong.get("task_status"), res_wrong.get("task_completed_now")))
        check("D13 首次证据写入记忆：updated、掌握度低于先验 0.30、无冲突、声明 active",
              mem_w.get("change_kind") == "updated" and mem_w.get("conflict_opened") is False
              and mem_w.get("after", {}).get("mastery", 1) < 0.30 and (mem_w.get("claim") or {}).get("status") == "active",
              {k: mem_w.get(k) for k in ("change_kind", "before", "after", "conflict_opened", "claim")})
        t_und_ref = None
        qa1b, res_w2 = ask(t_und, correct=False)
        mem_w2 = (res_w2.get("memory_updates") or [{}])[0]
        check("D13b 新手低掌握时再次答错：正常更新不触发 low_to_high 冲突（需至少 2 条先前证据），证据数累计为 2",
              mem_w2.get("change_kind") == "updated" and mem_w2.get("conflict_opened") is False
              and (mem_w2.get("state") or {}).get("conflict") is False
              and (mem_w2.get("state") or {}).get("evidence_count") == 2,
              {k: mem_w2.get(k) for k in ("change_kind", "conflict_opened", "after")} | {"ev": (mem_w2.get("state") or {}).get("evidence_count")})
        qa2, res_a2 = ask(t_und, correct=True)
        ev_a2 = res_a2.get("evaluation", {})
        mem_a2 = (res_a2.get("memory_updates") or [{}])[0]
        check("D14 低掌握（已有 2 条证据）后高可信答对 → 打开 low_to_high 冲突（conflict_opened，disputed 声明，不直接推翻旧判断）",
              ev_a2.get("score") == 1.0 and mem_a2.get("change_kind") == "conflict_opened" and mem_a2.get("conflict_opened") is True
              and (mem_a2.get("state") or {}).get("conflict") is True
              and (mem_a2.get("state") or {}).get("conflict_direction") == "low_to_high"
              and (mem_a2.get("claim") or {}).get("status") == "disputed" and mem_a2.get("after", {}).get("mastery", 1) < 0.45,
              {k: mem_a2.get(k) for k in ("change_kind", "conflict_opened", "after", "claim")} | {"conf": (mem_a2.get("state") or {}).get("conflict_direction")})
        st, nx2 = req("GET", f"/api/courses/{cid}/next")
        check("D15 存在冲突时推荐强制 DIAGNOSE 且指向该任务",
              st == 200 and nx2["recommendation"]["action"] == "DIAGNOSE" and nx2["recommendation"]["task_id"] == tid,
              {k: nx2["recommendation"].get(k) for k in ("action", "task_id", "rationale")} if st == 200 else nx2)
        st, lc = req("GET", f"/api/courses/{cid}/learning-center")
        check("D16 学习中心：冲突计数≥1 且包含该单元，进度/薄弱点/事件字段齐全",
              st == 200 and lc["progress"]["conflict_count"] >= 1 and any(c["unit_id"] == t_und["unit_id"] for c in lc["conflicts"])
              and isinstance(lc.get("weak_points"), list) and isinstance(lc.get("recent_events"), list) and isinstance(lc.get("tasks"), list),
              lc.get("progress") if st == 200 else lc)
        qa3, res_a3 = ask(t_und, correct=True, purpose="diagnose")
        mem_a3 = (res_a3.get("memory_updates") or [{}])[0]
        check("D17 冲突期再次答对 → 确认新状态（conflict_confirmed）：冲突关闭、掌握度回升、active 声明、任务完成",
              mem_a3.get("change_kind") == "conflict_confirmed" and mem_a3.get("conflict_resolved") is True
              and (mem_a3.get("state") or {}).get("conflict") is False and (mem_a3.get("claim") or {}).get("status") == "active"
              and mem_a3.get("after", {}).get("mastery", 0) >= 0.30
              and mem_a3.get("after", {}).get("mastery", 0) - mem_a3.get("before", {}).get("mastery", 0) >= 0.15
              and res_a3.get("task_status") == "completed",
              {k: mem_a3.get(k) for k in ("change_kind", "conflict_resolved", "before", "after", "claim")} | {"task": res_a3.get("task_status")})
        check("D18 任务 A 冲突确认后：disputed 与旧 active 均 superseded，唯一 active 声明 + memory_conflict_resolved(confirmed_new_state)",
              len([c for c in q("SELECT status FROM memory_claims WHERE course_id=? AND unit_id=? AND dimension='understand'", (cid, t_und["unit_id"])) if c["status"] == "active"]) == 1
              and any("confirmed_new_state" in (e["payload"] or "") for e in q("SELECT payload FROM learning_events WHERE course_id=? AND event_type='memory_conflict_resolved'", (cid,)))
              and not any(c["unit_id"] == t_und["unit_id"] for c in req("GET", f"/api/courses/{cid}/learning-center")[1]["conflicts"]),
              q("SELECT status, version FROM memory_claims WHERE course_id=? AND unit_id=? AND dimension='understand' ORDER BY version", (cid, t_und["unit_id"])))
        st, nx3 = req("GET", f"/api/courses/{cid}/next")
        low_after_confirm = float(mem_a3.get("after", {}).get("mastery", 1.0)) < 0.45
        check("D19 冲突解决后下一步不再强制 DIAGNOSE；若任务已通过但掌握度<0.45，则推荐同任务巩固（consolidation=true）",
              st == 200 and nx3["recommendation"]["action"] != "DIAGNOSE"
              and ((not low_after_confirm) or (nx3["recommendation"].get("consolidation") is True
                                               and nx3["recommendation"].get("task_id") == tid
                                               and "巩固" in nx3["recommendation"].get("rationale", ""))),
              {k: nx3["recommendation"].get(k) for k in ("action", "task_id", "consolidation", "rationale")} if st == 200 else nx3)

        # ---------- 任务 B：对（首次→高掌握、完成）→ 错（high_to_low 打开+任务重开）→ 对（误报恢复） ----------
        t_b = pick_task("understand", exclude_units=(t_und["unit_id"],), fresh=True)
        check("D20 找到第二个未开始的概念理解任务 B", t_b is not None, "none")
        if t_b is not None:
            qb1, res_b1 = ask(t_b, correct=True)
            mb1 = (res_b1.get("memory_updates") or [{}])[0]
            check("D21 任务 B 首次答对：掌握度≥0.60、任务完成、声明 active",
                  res_b1.get("task_status") == "completed" and res_b1.get("task_completed_now") is True
                  and mb1.get("change_kind") == "updated" and mb1.get("after", {}).get("mastery", 0) >= 0.60
                  and (mb1.get("claim") or {}).get("status") == "active",
                  {"task": res_b1.get("task_status"), "mem": {k: mb1.get(k) for k in ("change_kind", "after", "claim")}})
            qb2, res_b2 = ask(t_b, correct=False)
            mb2 = (res_b2.get("memory_updates") or [{}])[0]
            check("D22 任务 B 高掌握后强错误 → 打开 high_to_low 冲突（conflict_opened）、任务重开、写入 task_reopened 事件",
                  mb2.get("change_kind") == "conflict_opened" and mb2.get("conflict_opened") is True
                  and (mb2.get("state") or {}).get("conflict_direction") == "high_to_low"
                  and (mb2.get("claim") or {}).get("status") == "disputed"
                  and res_b2.get("task_status") == "in_progress" and res_b2.get("task_completed_now") is False
                  and any(e["event_type"] == "task_reopened" for e in q("SELECT event_type FROM learning_events WHERE course_id=? AND task_id=?", (cid, t_b["id"]))),
                  {"mem": {k: mb2.get(k) for k in ("change_kind", "conflict_opened", "before", "after", "claim")}, "task": res_b2.get("task_status")})
            st, nxb = req("GET", f"/api/courses/{cid}/next")
            check("D23 任务 B 冲突时下一步优先 DIAGNOSE 并指向任务 B",
                  st == 200 and nxb["recommendation"]["action"] == "DIAGNOSE" and nxb["recommendation"]["task_id"] == t_b["id"],
                  {k: nxb["recommendation"].get(k) for k in ("action", "task_id", "rationale")} if st == 200 else nxb)
            st, lcb = req("GET", f"/api/courses/{cid}/learning-center")
            check("D24 学习中心显示任务 B 单元冲突", st == 200 and any(c["unit_id"] == t_b["unit_id"] for c in lcb["conflicts"]), lcb.get("conflicts") if isinstance(lcb, dict) else lcb)
            qb3, res_b3 = ask(t_b, correct=True, purpose="diagnose")
            mb3 = (res_b3.get("memory_updates") or [{}])[0]
            check("D25 任务 B 冲突期再次答对 → 判定误报（conflict_false_alarm）、冲突关闭、掌握度恢复≥0.55、任务重新完成",
                  mb3.get("change_kind") == "conflict_false_alarm" and mb3.get("conflict_resolved") is True
                  and (mb3.get("state") or {}).get("conflict") is False and (mb3.get("claim") or {}).get("status") == "active"
                  and mb3.get("after", {}).get("mastery", 0) >= 0.55 and res_b3.get("task_status") == "completed",
                  {k: mb3.get(k) for k in ("change_kind", "conflict_resolved", "before", "after", "claim")} | {"task": res_b3.get("task_status")})
            claims_b = q("SELECT status, version FROM memory_claims WHERE course_id=? AND unit_id=? AND dimension='understand' ORDER BY version", (cid, t_b["unit_id"]))
            check("D26 任务 B 误报后：disputed 声明 retracted、旧 active superseded、仅一条 active、事件记录 false_alarm",
                  any(c["status"] == "retracted" for c in claims_b) and [c["status"] for c in claims_b].count("active") == 1
                  and any("false_alarm" in (e["payload"] or "") for e in q("SELECT payload FROM learning_events WHERE course_id=? AND event_type='memory_conflict_resolved'", (cid,))),
                  claims_b)
            st, lcb2 = req("GET", f"/api/courses/{cid}/learning-center")
            check("D27 误报恢复后学习中心不再显示任务 B 冲突", st == 200 and not any(c["unit_id"] == t_b["unit_id"] for c in lcb2["conflicts"]), lcb2.get("conflicts") if isinstance(lcb2, dict) else lcb2)

        # ---------- 任务 C：对（完成）→ 错（打开）→ 错（确认真实低掌握） ----------
        t_c = pick_task("understand", exclude_units=(t_und["unit_id"], t_b["unit_id"] if t_b else -1), fresh=True)
        check("D28 找到第三个未开始的概念理解任务 C", t_c is not None, "none")
        if t_c is not None:
            qc1, res_c1 = ask(t_c, correct=True)
            mc1 = (res_c1.get("memory_updates") or [{}])[0]
            check("D29 任务 C 首次答对：完成且掌握度≥0.60",
                  res_c1.get("task_status") == "completed" and mc1.get("after", {}).get("mastery", 0) >= 0.60,
                  {"task": res_c1.get("task_status"), "after": mc1.get("after")})
            qc2, res_c2 = ask(t_c, correct=False)
            mc2 = (res_c2.get("memory_updates") or [{}])[0]
            check("D30 任务 C 答错 → 打开 high_to_low 冲突并重开任务",
                  mc2.get("change_kind") == "conflict_opened" and res_c2.get("task_status") == "in_progress",
                  {"mem": mc2.get("change_kind"), "task": res_c2.get("task_status")})
            qc3, res_c3 = ask(t_c, correct=False, purpose="diagnose")
            mc3 = (res_c3.get("memory_updates") or [{}])[0]
            check("D31 任务 C 冲突期再次答错 → 确认新状态（conflict_confirmed）：掌握度低、active 声明生效、任务未完成",
                  mc3.get("change_kind") == "conflict_confirmed" and mc3.get("conflict_resolved") is True
                  and (mc3.get("state") or {}).get("conflict") is False and mc3.get("after", {}).get("mastery", 1) < 0.35
                  and (mc3.get("claim") or {}).get("status") == "active" and res_c3.get("task_status") == "in_progress",
                  {k: mc3.get(k) for k in ("change_kind", "before", "after", "claim")} | {"task": res_c3.get("task_status")})
            claims_c = q("SELECT status, version FROM memory_claims WHERE course_id=? AND unit_id=? AND dimension='understand' ORDER BY version", (cid, t_c["unit_id"]))
            check("D32 任务 C 确认后：旧 active 与 disputed 均 superseded、仅一条 active、事件 confirmed_new_state",
                  [c["status"] for c in claims_c].count("active") == 1 and not any(c["status"] == "disputed" for c in claims_c)
                  and len([e for e in q("SELECT payload FROM learning_events WHERE course_id=? AND event_type='memory_conflict_resolved'", (cid,)) if "confirmed_new_state" in (e["payload"] or "")]) >= 2,
                  claims_c)

        # ---------- 应用层级题目评分路径（优先情境/条件/误区型选择题；开放题仅作兜底） ----------
        t_apply = pick_task("apply")
        if t_apply is None:
            check("D33 找到应用层级任务", False, "none")
        else:
            st, qap = req("POST", f"/api/courses/{cid}/tasks/{t_apply['id']}/question?purpose=practice")
            ut_ap = unit_title_of(t_apply)
            qtype_ap = qap.get("question_type") if isinstance(qap, dict) else None
            rich = answer_for_question(qap["id"], ut_ap)
            st, rap = req("POST", f"/api/courses/{cid}/tasks/{t_apply['id']}/answer", {"question_id": qap["id"], "response": rich})
            ev_ap = rap.get("evaluation", {}) if isinstance(rap, dict) else {}
            opts_public_clean = all(set(o.keys()) == {"key", "text"} for o in qap.get("options", [])) if isinstance(qap, dict) else False
            if qtype_ap == "single_choice":
                # 离线出题已把应用层级从「写一段话踩关键词」升级为情境/条件/误区辨析选择题
                ok_ap = (
                    st == 200 and ev_ap.get("grading_method") == "deterministic_objective"
                    and ev_ap.get("score") == 1.0 and ev_ap.get("result") == "correct"
                    and ev_ap.get("evidence_strength") == 1.0 and opts_public_clean
                    and "下列关于" not in qap.get("prompt", "")
                )
                ap_name = "D33 应用层级练习题：情境/条件/误区型选择题，按确定性客观题判分（correct、证据强度 1.0）"
                rubric_ok = True
            else:
                ok_ap = (
                    st == 200 and ev_ap.get("grading_method") == "rubric_keyword" and ev_ap.get("score", 0) >= 0.70
                    and len(ev_ap.get("rubric_breakdown", [])) >= 2 and any(x.get("met") for x in ev_ap.get("rubric_breakdown", []))
                    and ev_ap.get("evidence_strength") == 0.52
                )
                ap_name = "D33 应用层级练习题（无可用知识点兜底开放题）：按评分细则评分，rubric_breakdown 命中、得分≥0.70、低证据强度 0.52"
                rubric_ok = True
            check(ap_name, ok_ap,
                  {"st": st, "type": qtype_ap, "prompt": (qap.get("prompt", "")[:60] if isinstance(qap, dict) else None),
                   "public_options_clean": opts_public_clean,
                   "ev": {k: ev_ap.get(k) for k in ("score", "result", "evidence_strength", "grading_method")} if isinstance(ev_ap, dict) else ev_ap})
            check("D34 应用层级题作答写入记忆并返回反馈/下一步",
                  isinstance(rap, dict) and rap.get("memory_updates") and rap["memory_updates"][0].get("after") is not None
                  and ev_ap.get("feedback") and isinstance(ev_ap.get("rubric_breakdown"), list) and rap.get("next") and rubric_ok,
                  rap.get("memory_updates") if isinstance(rap, dict) else rap)

        # ---------- 校验 ----------
        st, e1 = req("POST", f"/api/courses/{cid}/tasks/{tid}/answer", {"question_id": qa3["id"], "response": ""})
        check("D35 空作答 → 400", st == 400, (st, e1))
        st, e2 = req("POST", f"/api/courses/{cid}/tasks/{tid}/answer", {"question_id": 999999, "response": "abc"})
        check("D36 不存在的题目 → 400", st == 400, (st, e2))
        st, e3 = req("POST", f"/api/courses/{cid}/tasks/{tid}/answer", {"response": "abc"})
        check("D37 缺少 question_id → 422", st == 422, (st, e3))
        st, e4 = req("POST", f"/api/courses/999/tasks/{tid}/answer", {"question_id": qa3["id"], "response": "abc"})
        check("D38 不存在课程作答 → 404", st == 404, (st, e4))

        # ---------- 课程问答 ----------
        st, qa_res = req("POST", f"/api/courses/{cid}/ask", {"question": "哈希表查找的平均时间复杂度是多少？为什么会出现冲突？"})
        check("D39 课程问答：带引文/相关单元/记忆上下文的回答",
              st == 200 and len(qa_res.get("answer", "")) >= 10 and len(qa_res.get("citations", [])) >= 1
              and "memory_context" in qa_res and "related_units" in qa_res,
              {"st": st, "keys": list(qa_res.keys()) if isinstance(qa_res, dict) else str(qa_res)[:200],
               "answer": str(qa_res.get("answer", ""))[:80] if isinstance(qa_res, dict) else None})
        st, e5 = req("POST", f"/api/courses/{cid}/ask", {"question": "   "})
        check("D40 空提问 → 400", st == 400, (st, e5))
        check("D41 问答写入 question_asked 事件", any(e["event_type"] == "question_asked" for e in q("SELECT event_type FROM learning_events WHERE course_id=?", (cid,))))

        st, ivs = req("GET", f"/api/courses/{cid}/interventions")
        check("D42 教学干预：材料投放已记录（含动作/中文名/理由/任务）",
              st == 200 and len(ivs.get("interventions", [])) >= 2
              and all(i.get("action") and i.get("action_zh") and i.get("rationale") for i in ivs.get("interventions", [])),
              (st, len(ivs.get("interventions", [])) if isinstance(ivs, dict) else ivs))

        # ================================================================== #
        section("E. 学习中心 / 记忆管理 / 人工修正 / 遗忘 / 事件")
        # ================================================================== #
        st, lc2 = req("GET", f"/api/courses/{cid}/learning-center")
        prog = lc2.get("progress", {}) if st == 200 else {}
        check("E1 学习中心进度统计正确（完成任务数/薄弱点/到期复习/下一步）",
              st == 200 and prog.get("total_tasks") == course.get("task_count") and prog.get("completed_tasks", -1) >= 3
              and isinstance(lc2.get("due_reviews"), list) and lc2.get("next", {}).get("action") in health["actions"], prog)
        st, mem = req("GET", f"/api/courses/{cid}/memory")
        summ = mem.get("summary", {}) if st == 200 else {}
        check("E2 记忆视图：summary/units/conflicts/events/interventions 完整",
              st == 200 and all(k in summ for k in ("unit_count", "state_count", "claim_count", "conflict_count", "event_count"))
              and isinstance(mem.get("units"), list) and isinstance(mem.get("events"), list), summ)
        db_events = q("SELECT COUNT(*) AS n FROM learning_events WHERE course_id=?", (cid,))[0]["n"]
        check("E3 记忆事件计数与 learning_events 实际行数一致", summ.get("event_count") == db_events, (summ.get("event_count"), db_events))
        st, evs = req("GET", f"/api/courses/{cid}/memory/events?limit=5")
        check("E4 事件分页：limit=5 返回 5 条，total 为全量",
              st == 200 and len(evs.get("events", [])) == 5 and evs.get("total") == db_events,
              (len(evs.get("events", [])), evs.get("total")))
        evs2 = req("GET", f"/api/courses/{cid}/memory/events?limit=5&offset=5")[1]
        check("E5 事件分页 offset 生效（两页 id 不重叠）",
              not ({e["id"] for e in evs["events"]} & {e["id"] for e in evs2["events"]})
              and len(evs2["events"]) == min(5, max(0, db_events - 5)),
              (len(evs2.get("events", [])), db_events))
        st, evf = req("GET", f"/api/courses/{cid}/memory/events?event_type=memory_conflict")
        check("E6 事件类型筛选：memory_conflict 全部匹配且计数一致",
              st == 200 and len(evf.get("events", [])) >= 3 and all(e["event_type"] == "memory_conflict" for e in evf["events"])
              and evf.get("total") == len(evf["events"]),
              (st, evf.get("total") if isinstance(evf, dict) else None))
        st, evnone = req("GET", f"/api/courses/{cid}/memory/events?event_type=not_exists")
        check("E7 不存在事件类型 → total=0, events=[]", st == 200 and evnone.get("total") == 0 and evnone.get("events") == [],
              evnone.get("total") if isinstance(evnone, dict) else evnone)
        st, _ = req("GET", f"/api/courses/{cid}/memory/events?limit=0")
        check("E8 非法分页 limit=0 → 422", st == 422, st)
        st, _ = req("GET", f"/api/courses/{cid}/memory/events?limit=1000")
        check("E9 超限分页 limit=1000 → 422", st == 422, st)
        types_sum = sum(t["count"] for t in evf.get("event_types", [])) if isinstance(evf, dict) else -1
        check("E10 event_types 分类计数之和等于总事件数", types_sum == db_events, (types_sum, db_events))

        units_view = mem.get("units", []) if isinstance(mem, dict) else []
        target = None
        for uv in units_view:
            for stv in uv.get("states", []):
                if stv.get("evidence_count", 0) >= 3:
                    target = (uv["unit_id"], stv["dimension"], uv["unit_title"])
                    break
            if target:
                break
        check("E11 找到已有多次证据的状态用于人工修正", target is not None, [(u["unit_title"], s.get("dimension"), s.get("evidence_count")) for u in units_view for s in u.get("states", [])])
        if target:
            tuid, tdim, ttitle = target
            claims_before = q("SELECT version FROM memory_claims WHERE course_id=? AND unit_id=? AND dimension=? ORDER BY version", (cid, tuid, tdim))
            st, corr = req("POST", f"/api/courses/{cid}/memory/correct",
                           {"unit_id": tuid, "dimension": tdim, "mastery": 0.42, "reason": "E2E 人工修正：课堂口头提问确认"})
            check("E12 人工修正：返回 ok/新掌握度 0.42/声明版本递增/事件 id",
                  st == 200 and corr.get("ok") is True and corr.get("mastery") == 0.42
                  and corr.get("claim_version") == len(claims_before) + 1 and corr.get("event_id"),
                  (st, corr, len(claims_before)))
            st, mem_after = req("GET", f"/api/courses/{cid}/memory")
            uv = next((u for u in mem_after["units"] if u["unit_id"] == tuid), {})
            sv = next((s for s in uv.get("states", []) if s["dimension"] == tdim), {})
            dim_claims = [(c["version"], c["status"]) for c in uv.get("claims", []) if c["dimension"] == tdim]
            check("E13 修正后记忆视图：掌握度 0.42、置信度 0.98、仅一条 active 声明且版本最新",
                  sv.get("mastery") == 0.42 and sv.get("confidence") == 0.98
                  and (sv.get("active_claim") or {}).get("version") == corr.get("claim_version")
                  and sum(1 for _, s in dim_claims if s == "active") == 1,
                  {"mastery": sv.get("mastery"), "conf": sv.get("confidence"), "active": sv.get("active_claim"), "claims": dim_claims})
            check("E14 修正写入 memory_corrected 事件且声明历史保留版本号连续",
                  any(e["event_type"] == "memory_corrected" for e in q("SELECT event_type FROM learning_events WHERE course_id=?", (cid,)))
                  and [v for v, _ in dim_claims] == list(range(1, len(dim_claims) + 1)), dim_claims)
        st, e = req("POST", f"/api/courses/{cid}/memory/correct", {"unit_id": 999999, "dimension": "understand", "mastery": 0.5})
        check("E15 修正不存在单元 → 404", st == 404, (st, e))
        st, e = req("POST", f"/api/courses/{cid}/memory/correct", {"unit_id": target[0] if target else 0, "dimension": "bogus", "mastery": 0.5})
        check("E16 修正非法维度 → 400", st == 400, (st, e))
        st, e = req("POST", f"/api/courses/{cid}/memory/correct", {"unit_id": target[0] if target else 0, "dimension": "understand", "mastery": 1.5})
        check("E17 修正掌握度越界（1.5）→ 400", st == 400, (st, e))
        st, e = req("POST", f"/api/courses/{cid}/memory/correct", {"unit_id": target[0] if target else 0, "dimension": "understand", "mastery": -0.1})
        check("E18 修正掌握度越界（-0.1）→ 400", st == 400, (st, e))
        other_unit = q("SELECT id FROM knowledge_units WHERE course_id=? ORDER BY id LIMIT 1", (md_course_id,)) if md_course_id else []
        if other_unit:
            st, e = req("POST", f"/api/courses/{cid}/memory/correct", {"unit_id": other_unit[0]["id"], "dimension": "understand", "mastery": 0.5})
            check("E19 修正其他课程的单元 id → 404", st == 404, (st, e))

        if target:
            tuid, tdim, ttitle = target
            st, fg = req("POST", f"/api/courses/{cid}/memory/forget", {"unit_id": tuid, "dimension": tdim})
            check("E20 遗忘某单元维度：removed 列表含 1 项、返回事件 memory_forgotten",
                  st == 200 and isinstance(fg.get("removed"), list) and len(fg["removed"]) == 1
                  and fg["removed"][0].get("dimension") == tdim and fg.get("event_id"), (st, fg))
            st, mem_f = req("GET", f"/api/courses/{cid}/memory")
            uv = next((u for u in mem_f["units"] if u["unit_id"] == tuid), {"states": [], "claims": []})
            check("E21 遗忘后该维度状态消失，相关声明全部标记 forgotten",
                  tdim not in [s["dimension"] for s in uv.get("states", [])]
                  and all(c["status"] == "forgotten" for c in q("SELECT status FROM memory_claims WHERE course_id=? AND unit_id=? AND dimension=?", (cid, tuid, tdim))),
                  {"states": [s.get("dimension") for s in uv.get("states", [])],
                   "claims": q("SELECT status, version FROM memory_claims WHERE course_id=? AND unit_id=? AND dimension=?", (cid, tuid, tdim))})
            st, fg2 = req("POST", f"/api/courses/{cid}/memory/forget", {"unit_id": tuid, "dimension": tdim})
            check("E22 重复遗忘幂等：removed=[] 且返回 ok", st == 200 and fg2.get("removed") == [] and fg2.get("ok") is True, (st, fg2))
        st, e = req("POST", f"/api/courses/{cid}/memory/forget", {"unit_id": 999999})
        check("E23 遗忘不存在单元 → 404", st == 404, (st, e))

        # ================================================================== #
        section("F. 重编排与记忆保留")
        # ================================================================== #
        st, d_before = req("GET", f"/api/courses/{cid}")
        completed_tasks = [t for t in d_before["tasks"] if t["status"] == "completed"]
        kept_task = next((t for t in completed_tasks if any(k in (t.get("unit_title") or t["title"]) for k in ("查找", "排序", "哈希表"))), None)
        if kept_task is None and completed_tasks:
            kept_task = completed_tasks[0]
        if kept_task is None:
            check("F1 找到已完成任务用于重编排保留测试", False, "no completed task")
        else:
            kept_title = next((u["title"] for u in d_before["units"] if u["id"] == kept_task["unit_id"]), "")
            focus = ["查找", "排序", "哈希表"] + ([kept_title] if kept_title and kept_title not in {"查找", "排序", "哈希表"} else [])
            st, rp = req("POST", f"/api/courses/{cid}/replan", {"time_budget_minutes": 380, "depth": "understand", "focus_topics": focus})
            rep = rp.get("replan_report", {}) if isinstance(rp, dict) else {}
            check("F1 重编排（预算 380/深度 understand）：成功、覆盖 100%、返回 replan_report、任务数变化",
                  st == 200 and rep.get("coverage_rate") == 1.0 and rep.get("feasible") is True
                  and rp.get("time_budget_minutes") == 380 and rp.get("task_count") != d_before.get("task_count"),
                  {"st": st, "tasks": rp.get("task_count") if isinstance(rp, dict) else None, "before": d_before.get("task_count"), "focus": focus,
                   "rep": {k: rep.get(k) for k in ("coverage_rate", "feasible", "total_estimated_minutes")} if isinstance(rep, dict) else rep})
            kept_after = next((t for t in rp.get("tasks", []) if t["unit_id"] == kept_task["unit_id"] and t["level"] == "understand"), None)
            check("F2 重编排后原有已完成状态按（单元, 层级）保留", kept_after is not None and kept_after["status"] == "completed",
                  {"kept": kept_task.get("title"), "after": kept_after})
            check("F3 重编排后记忆状态与事件未丢失",
                  len(q("SELECT id FROM student_states WHERE course_id=?", (cid,))) >= 1
                  and len(q("SELECT id FROM learning_events WHERE course_id=?", (cid,))) >= 10,
                  (len(q("SELECT id FROM student_states WHERE course_id=?", (cid,))), len(q("SELECT id FROM learning_events WHERE course_id=?", (cid,)))))
        st, rp2 = req("POST", f"/api/courses/{cid}/replan", {"focus_topics": ["图", "最短路径"], "time_budget_minutes": 520, "depth": "apply"})
        rep2 = rp2.get("replan_report", {}) if isinstance(rp2, dict) else {}
        check("F4 切换聚焦点（图/最短路径）重编排：覆盖 100%、先修 0 违规、预算可行",
              st == 200 and rep2.get("coverage_rate") == 1.0 and not rep2.get("prerequisite_violations")
              and rep2.get("feasible") is True and isinstance(rep2.get("warnings"), list),
              {"st": st, "rep": {k: rep2.get(k) for k in ("coverage_rate", "prerequisite_violations", "warnings", "total_estimated_minutes")} if isinstance(rep2, dict) else rep2})
        st, e = req("POST", "/api/courses/999/replan", {"time_budget_minutes": 200})
        check("F5 重编排不存在课程 → 404", st == 404, (st, e))
        st, e = req("POST", f"/api/courses/{cid}/replan", {"depth": "bogus"})
        check("F6 重编排非法深度 → 400", st == 400, (st, e))

        # ================================================================== #
        section("G. 跨课程记忆迁移")
        # ================================================================== #
        st, c2 = req("POST", "/api/courses/from-samples", {
            "title": "E2E 迁移目标课程",
            "goal": "深入分析排序与查找",
            "depth": "analyze",
            "time_budget_minutes": 600,
            "sample_files": ["教材A_数据结构理论.md", "教材B_数据结构实践.md", "教材C_数据结构进阶.md"],
            "focus_topics": ["排序", "查找"],
        })
        mg = c2.get("migration", {}) if isinstance(c2, dict) else {}
        has_mig = bool(mg.get("inherited") or mg.get("diagnostic_required"))
        check("G1 新建更高深度课程：自动迁移旧课程记忆（继承或待诊断参考）",
              st == 200 and has_mig,
              {"st": st, "inherited": len(mg.get("inherited", [])), "diag": len(mg.get("diagnostic_required", [])), "skipped": len(mg.get("skipped", []))})
        if has_mig and st == 200:
            cid2 = c2["id"]
            migrated_states = q("SELECT unit_id, dimension, needs_verification, confidence, evidence_count, meta FROM student_states WHERE course_id=?", (cid2,))
            check("G2 迁移状态写入新课程：带来源课程信息，不同深度为参考（needs_verification=true）",
                  len(migrated_states) >= 1
                  and all(("migrated_from" in (r["meta"] or "") or "migrated_reference" in (r["meta"] or "")) for r in migrated_states)
                  and any(r["needs_verification"] for r in migrated_states),
                  migrated_states[:3])
            st, nx_m = req("GET", f"/api/courses/{cid2}/next")
            rec_m = nx_m.get("recommendation", {}) if st == 200 else {}
            check("G3 存在待验证迁移记忆时下一步优先 DIAGNOSE",
                  st == 200 and rec_m.get("action") == "DIAGNOSE",
                  {k: rec_m.get(k) for k in ("action", "task_id", "rationale")} if isinstance(rec_m, dict) else rec_m)
            check("G4 迁移事件写入 memory_migrated",
                  any(e["event_type"] == "memory_migrated" for e in q("SELECT event_type FROM learning_events WHERE course_id=?", (cid2,))))
            if rec_m.get("task_id"):
                tmig = rec_m["task_id"]
                st, qm = req("POST", f"/api/courses/{cid2}/tasks/{tmig}/question?purpose=diagnose")
                um = q("SELECT u.title FROM course_tasks t JOIN knowledge_units u ON u.id=t.unit_id WHERE t.id=?", (tmig,))
                utitle = um[0]["title"] if um else ""
                st, rm = req("POST", f"/api/courses/{cid2}/tasks/{tmig}/answer", {"question_id": qm["id"], "response": answer_for_question(qm["id"], utitle)})
                check("G5 完成迁移诊断作答后：needs_verification 解除并继续学习",
                      st == 200 and rm.get("memory_updates") and all(not u["state"]["needs_verification"] for u in rm["memory_updates"]),
                      (st, [m.get("state", {}).get("needs_verification") for m in rm.get("memory_updates", [])] if isinstance(rm, dict) else rm))

        # ================================================================== #
        section("H. 演示种子课程（独立学习者 #2：复习优先级 / 冲突诊断 / 幂等）")
        # ================================================================== #
        user2 = register_user("e2e_user2", "E2E 用户2")
        token2 = user2["token"]
        old_token = AUTH_TOKEN
        AUTH_TOKEN = token2
        st, seed = req("POST", "/api/demo/seed", {"force": True})
        seed_info = seed.get("seed") or {} if isinstance(seed, dict) else {}
        check("H1 一键载入演示课程：12 任务、已完成 3、模拟历史、冲突 1",
              st == 200 and seed.get("task_count") == 12 and seed.get("completed_tasks") == 3
              and seed_info.get("created") is True and seed_info.get("simulated_answers", 0) >= 3,
              {"st": st, "tasks": seed.get("task_count") if isinstance(seed, dict) else None,
               "completed": seed.get("completed_tasks") if isinstance(seed, dict) else None, "seed": seed_info})
        scid = seed.get("id")
        st, slc = req("GET", f"/api/courses/{scid}/learning-center")
        sp = slc.get("progress", {}) if st == 200 else {}
        check("H2 种子学习中心：到期复习≥1、待处理冲突≥1、薄弱点≥1",
              st == 200 and sp.get("due_review_count", 0) >= 1 and sp.get("conflict_count", 0) >= 1 and sp.get("weak_count", 0) >= 1, sp)
        st, snx = req("GET", f"/api/courses/{scid}/next")
        srec = snx.get("recommendation", {}) if st == 200 else {}
        check("H3 种子下一步：冲突优先 → DIAGNOSE",
              st == 200 and srec.get("action") == "DIAGNOSE" and srec.get("task_id"),
              {k: srec.get(k) for k in ("action", "task_id", "rationale")} if isinstance(srec, dict) else srec)
        if srec.get("task_id"):
            stid = srec["task_id"]
            st, smat = req("GET", f"/api/courses/{scid}/tasks/{stid}/material")
            check("H4 冲突任务材料：action=DIAGNOSE、冲突状态、学习要点与引文齐全",
                  st == 200 and smat.get("action") == "DIAGNOSE" and smat.get("state", {}).get("conflict") is True
                  and smat.get("key_points") and smat.get("citations"),
                  (st, smat.get("action") if isinstance(smat, dict) else smat))
            st, sq = req("POST", f"/api/courses/{scid}/tasks/{stid}/question?purpose=diagnose")
            sut = q("SELECT u.title FROM course_tasks t JOIN knowledge_units u ON u.id=t.unit_id WHERE t.id=?", (stid,))
            st, sr = req("POST", f"/api/courses/{scid}/tasks/{stid}/answer", {"question_id": sq["id"], "response": answer_for_question(sq["id"], sut[0]["title"] if sut else "")})
            check("H5 诊断答对 → 判定误报并解除冲突",
                  st == 200 and sr.get("memory_updates") and sr["memory_updates"][0].get("change_kind") == "conflict_false_alarm",
                  (st, sr.get("memory_updates") if isinstance(sr, dict) else sr))
            st, snx2 = req("GET", f"/api/courses/{scid}/next")
            srec2 = snx2.get("recommendation", {}) if st == 200 else {}
            check("H6 冲突解决后下一步切换为到期复习（REVIEW，is_review=true，理由含遗忘风险）",
                  st == 200 and srec2.get("action") == "REVIEW" and srec2.get("is_review") is True
                  and srec2.get("rationale") and "遗忘" in srec2.get("rationale", ""),
                  {k: srec2.get(k) for k in ("action", "is_review", "task_id", "rationale")} if isinstance(srec2, dict) else srec2)
            if srec2.get("task_id") and srec2.get("action") == "REVIEW":
                rtid = srec2["task_id"]
                st, rmat = req("GET", f"/api/courses/{scid}/tasks/{rtid}/material?action=REVIEW")
                check("H7 复习材料：action=REVIEW、记录 review_served 事件",
                      st == 200 and rmat.get("action") == "REVIEW"
                      and any(e["event_type"] == "review_served" for e in q("SELECT event_type FROM learning_events WHERE course_id=? AND task_id=?", (scid, rtid))),
                      (st, rmat.get("action") if isinstance(rmat, dict) else rmat))
                st, rq = req("POST", f"/api/courses/{scid}/tasks/{rtid}/question?purpose=review")
                rut = q("SELECT u.title FROM course_tasks t JOIN knowledge_units u ON u.id=t.unit_id WHERE t.id=?", (rtid,))
                st, rr = req("POST", f"/api/courses/{scid}/tasks/{rtid}/answer", {"question_id": rq["id"], "response": answer_for_question(rq["id"], rut[0]["title"] if rut else "")})
                check("H8 完成复习作答：评分正常、记忆更新且 review_count 增加",
                      st == 200 and rr.get("evaluation", {}).get("score", 0) >= 0.70
                      and rr.get("memory_updates")
                      and (rr["memory_updates"][0].get("state", {}).get("review_count", 0) or 0) >= 1,
                      (st, rr.get("evaluation", {}).get("score") if isinstance(rr, dict) else rr,
                       rr.get("memory_updates", [{}])[0].get("state", {}).get("review_count") if isinstance(rr, dict) and rr.get("memory_updates") else None))
        st, seed2 = req("POST", "/api/demo/seed", {"force": False})
        check("H9 重复 seed（force=false）幂等：返回同一课程且 created=false",
              st == 200 and seed2.get("id") == scid and (seed2.get("seed") or {}).get("created") is False,
              {"id": seed2.get("id") if isinstance(seed2, dict) else None, "seed": seed2.get("seed") if isinstance(seed2, dict) else None})

        # ================================================================== #
        AUTH_TOKEN = old_token
        section("I. 删除课程与级联清理")
        # ================================================================== #
        if md_course_id:
            st, dl = req("DELETE", f"/api/courses/{md_course_id}")
            check("I1 删除上传课程成功", st == 200 and dl.get("deleted") is True, (st, dl))
            st, _ = req("GET", f"/api/courses/{md_course_id}")
            check("I2 删除后详情 → 404", st == 404, st)
            leftover = {}
            for tbl in ("documents", "document_chunks", "knowledge_nodes", "knowledge_edges", "knowledge_sources",
                        "knowledge_units", "course_tasks", "task_dependencies", "assessments", "student_states",
                        "memory_claims", "learning_events", "teaching_interventions"):
                n = q(f"SELECT COUNT(*) AS n FROM {tbl} WHERE course_id=?", (md_course_id,))[0]["n"]
                if n:
                    leftover[tbl] = n
            check("I3 删除课程后各关联表无残留", leftover == {}, leftover)
            leftover_files = [p.name for p in (DATA_DIR / "uploads").glob(f"course{md_course_id}_*")]
            check("I3b 删除课程后其上传的源文件同步清理", not leftover_files, leftover_files)
            st, e = req("DELETE", "/api/courses/999999")
            check("I4 删除不存在课程 → 404", st == 404, (st, e))
        st, courses_after = req("GET", "/api/courses")
        check("I5 课程列表与数据库一致", st == 200 and len(courses_after.get("courses", [])) == q("SELECT COUNT(*) AS n FROM courses WHERE user_id=?", (MAIN_UID,))[0]["n"],
              (len(courses_after.get("courses", [])) if isinstance(courses_after, dict) else None,))
        st, users_after = req("GET", "/api/courses", token=token2)
        check("I6 学习者 #2 独立拥有种子课程", st == 200 and len(users_after.get("courses", [])) == 1
              and users_after["courses"][0]["id"] == scid,
              [c.get("id") for c in users_after.get("courses", [])] if isinstance(users_after, dict) else users_after)

        # ================================================================== #
        section("J. 数据库级一致性审计")
        # ================================================================== #
        courses = q("SELECT id, title, depth, status FROM courses")
        check("J1 所有课程 status=ready", all(c["status"] == "ready" for c in courses), courses)
        bad_version, multi_active, bad_status, bad_evidence = [], [], [], []
        rows = q("SELECT id, course_id, unit_id, dimension, version, status, evidence_event_ids FROM memory_claims ORDER BY course_id, unit_id, dimension, version")
        groups = {}
        for r in rows:
            groups.setdefault((r["course_id"], r["unit_id"], r["dimension"]), []).append(r)
        valid_status = {"active", "superseded", "disputed", "retracted", "forgotten"}
        ev_ids = {r["id"] for r in q("SELECT id FROM learning_events")}
        for key, grp in groups.items():
            vs = [g["version"] for g in grp]
            if vs != list(range(1, len(vs) + 1)):
                bad_version.append((key, vs))
            if sum(1 for g in grp if g["status"] == "active") > 1:
                multi_active.append((key, [g["version"] for g in grp if g["status"] == "active"]))
            for g in grp:
                if g["status"] not in valid_status:
                    bad_status.append((g["id"], g["status"]))
                for eid in json.loads(g["evidence_event_ids"] or "[]"):
                    if eid not in ev_ids:
                        bad_evidence.append((g["id"], eid))
        check("J2 声明版本号在每个（单元×维度）内从 1 连续递增", not bad_version, bad_version[:3])
        check("J3 任何（单元×维度）最多一条 active 声明", not multi_active, multi_active[:3])
        check("J4 声明状态合法 & 证据事件引用均存在", not bad_status and not bad_evidence, {"bad_status": bad_status[:3], "bad_evidence": bad_evidence[:3]})
        st_rows = q("SELECT course_id, unit_id, dimension, mastery, conflict FROM student_states")
        no_claims = [s for s in st_rows if q("SELECT COUNT(*) AS n FROM memory_claims WHERE course_id=? AND unit_id=? AND dimension=?", (s["course_id"], s["unit_id"], s["dimension"]))[0]["n"] < 1]
        check("J5 每个学生状态至少有一条声明历史", not no_claims, no_claims[:3])
        missing_claims = []
        for s in st_rows:
            act = q("SELECT COUNT(*) AS n FROM memory_claims WHERE course_id=? AND unit_id=? AND dimension=? AND status='active'", (s["course_id"], s["unit_id"], s["dimension"]))[0]["n"]
            disp = q("SELECT COUNT(*) AS n FROM memory_claims WHERE course_id=? AND unit_id=? AND dimension=? AND status='disputed'", (s["course_id"], s["unit_id"], s["dimension"]))[0]["n"]
            if act != 1 or disp != (1 if s["conflict"] else 0):
                missing_claims.append({"state": s, "active": act, "disputed": disp})
        check("J6 每个现存学生状态恰好 1 条 active 声明；冲突中另有且仅有 1 条 disputed 声明",
              not missing_claims, missing_claims[:3])
        orphan_claims = q("SELECT c.id FROM memory_claims c LEFT JOIN knowledge_units u ON u.id=c.unit_id AND u.course_id=c.course_id WHERE u.id IS NULL")
        check("J7 无孤立声明（单元存在于同一课程）", not orphan_claims, orphan_claims[:3])
        evs_all = q("SELECT event_type, payload FROM learning_events")
        bad_payload = [e for e in evs_all if e["payload"] and not _is_json(e["payload"])]
        known = {"course_created", "task_started", "material_served", "question_generated", "answer_submitted", "task_completed",
                 "task_reopened", "review_served", "review_completed", "memory_conflict", "memory_conflict_resolved", "memory_updated",
                 "memory_corrected", "memory_forgotten", "memory_migrated", "question_asked"}
        unknown = sorted({e["event_type"] for e in evs_all} - known)
        check("J8 全部学习事件 payload 为合法 JSON 且事件类型均在登记集合内", not bad_payload and not unknown,
              {"bad_payload": bad_payload[:2], "unknown": unknown})
        srcs = q("SELECT s.id, s.course_id, s.node_id, s.chunk_id, s.quote, c.text AS chunk_text FROM knowledge_sources s JOIN document_chunks c ON c.id=s.chunk_id JOIN knowledge_nodes n ON n.id=s.node_id AND n.course_id=s.course_id")
        tot_src = q("SELECT COUNT(*) AS n FROM knowledge_sources")[0]["n"]
        empty_quote = [s["id"] for s in srcs if not (s["quote"] or "").strip()]
        check("J9 全部知识来源均可关联到有效节点与片段且引文非空", len(srcs) == tot_src and not empty_quote and tot_src > 0,
              {"linked": len(srcs), "total": tot_src, "empty_quote": empty_quote[:3]})
        bad_edges = q("SELECT e.id FROM knowledge_edges e LEFT JOIN knowledge_nodes a ON a.id=e.source_id AND a.course_id=e.course_id LEFT JOIN knowledge_nodes b ON b.id=e.target_id AND b.course_id=e.course_id WHERE a.id IS NULL OR b.id IS NULL")
        check("J10 全部知识边端点存在于同一课程节点集合", not bad_edges, bad_edges[:3])
        bad_tasks = q("SELECT t.id FROM course_tasks t LEFT JOIN knowledge_units u ON u.id=t.unit_id AND u.course_id=t.course_id WHERE u.id IS NULL")
        bad_status_task = q("SELECT id, status FROM course_tasks WHERE status NOT IN ('not_started','in_progress','completed')")
        check("J11 全部任务均指向本课程知识单元且状态合法", not bad_tasks and not bad_status_task, {"bad_tasks": bad_tasks[:3], "bad_status": bad_status_task[:3]})
        as_rows = q("SELECT id, quality FROM assessments")
        bad_q = [r for r in as_rows if r["quality"] and not (json.loads(r["quality"]) or {}).get("passed", True)]
        check("J12 全部生成题目通过质量门控", not bad_q, bad_q[:3])

        import unicodedata as _ud

        def norm(s):
            return _re.sub(r"[\s#*`>_\-|]", "", _re.sub(r"\s+", "", _ud.normalize("NFKC", s or "")))

        matched = 0
        for s in srcs:
            qn = norm(s["quote"])[:40]
            if qn and qn in norm(s["chunk_text"]):
                matched += 1
        ratio = matched / len(srcs) if srcs else 1.0
        check("J13 引文与来源片段文本可匹配率≥0.90", ratio >= 0.90, {"matched": matched, "total": len(srcs), "ratio": round(ratio, 3)})
        missing_files = []
        for d in q("SELECT meta FROM documents"):
            try:
                sp = (json.loads(d["meta"] or "{}") or {}).get("source_path")
            except Exception:
                sp = None
            if sp and not Path(sp).exists():
                missing_files.append(sp)
        check("J14 文档记录的已上传源文件均存在", not missing_files, missing_files[:3])
        replay_ok, replay_cnt, replay_detail = _replay_check()
        check("J15 事件链重放：仅凭 memory_updated 事件即可按公式重建每次掌握度更新与声明版本，且与记录一致",
              replay_ok and replay_cnt > 0, {"checked": replay_cnt, "issues": replay_detail})

        # ================================================================== #
        section("K. 图谱多跳根因诊断（先修链 × 长期记忆）")
        # ================================================================== #
        user3 = register_user("e2e_user3", "E2E 用户3")
        token3 = user3["token"]
        old_token = AUTH_TOKEN
        AUTH_TOKEN = token3
        st, kc = req("POST", "/api/courses/from-samples", {
            "title": "K 根因诊断课程", "goal": "掌握哈希表并能应用", "depth": "apply",
            "time_budget_minutes": 600,
            "sample_files": ["教材A_数据结构理论.md", "教材B_数据结构实践.md", "教材C_数据结构进阶.md"],
            "focus_topics": ["哈希表"],
        })
        kcid = kc.get("id") if st == 200 else None
        ktasks = kc.get("tasks", []) if st == 200 else []
        kunits = {u["id"]: u for u in kc.get("units", [])} if st == 200 else {}
        kt = next((t for t in ktasks if kunits.get(t["unit_id"], {}).get("title") == "哈希表" and t["level"] == "apply"), None)
        check("K0 诊断测试课程创建成功（聚焦哈希表），存在「哈希表·应用练习」任务且单元有先修",
              st == 200 and kcid and kt is not None and bool(kunits[kt["unit_id"]].get("prerequisite_unit_ids")),
              (st, str(kc)[:150] if st != 200 else (kt or {}).get("title")))
        if kt is not None:
            st, kd0 = req("GET", f"/api/courses/{kcid}/tasks/{kt['id']}/diagnosis")
            rc0 = kd0.get("root_causes", []) if isinstance(kd0, dict) else []
            check("K1 诊断接口：沿先修链检查先修单元，返回根因假设/首要假设/诊断计划（离线规则模式）",
                  st == 200 and kd0.get("target_unit_title") == "哈希表" and len(kd0.get("ancestors_checked", [])) >= 1
                  and len(rc0) >= 1 and kd0.get("primary_hypothesis") and kd0.get("plan") and kd0.get("used_llm") is False,
                  (st, {k: kd0.get(k) for k in ("target_unit_title", "ancestors_checked", "primary_hypothesis")} if isinstance(kd0, dict) else kd0))
            check("K2 未学习场景：先修「查找」被列为候选根因，所有候选信号为 missing_evidence（尚无学习证据）",
                  any(rc["unit_title"] == "查找" for rc in rc0) and all("missing_evidence" in rc.get("signals", []) for rc in rc0),
                  [(rc.get("unit_title"), rc.get("signals")) for rc in rc0])

            def k_answer(task, correct):
                stq, qd = req("POST", f"/api/courses/{kcid}/tasks/{task['id']}/question?purpose=practice")
                resp = answer_for_question(qd["id"], kunits[task["unit_id"]]["title"]) if correct else wrong_for_question(qd["id"])
                return req("POST", f"/api/courses/{kcid}/tasks/{task['id']}/answer", {"question_id": qd["id"], "response": resp})

            lookup_uid = next((a["unit_id"] for a in kd0.get("ancestors_checked", []) if a["unit_title"] == "查找"), None)
            simulated = []
            for anc in kd0.get("ancestors_checked", []):
                at = next((t for t in ktasks if t["unit_id"] == anc["unit_id"] and t["level"] == "understand"), None) \
                    or next((t for t in ktasks if t["unit_id"] == anc["unit_id"]), None)
                if at is None:
                    continue
                correct = anc["unit_id"] != lookup_uid
                sta, ra = k_answer(at, correct)
                mu = (ra.get("memory_updates") or [{}])[0] if isinstance(ra, dict) else {}
                simulated.append({"unit": anc["unit_title"], "level": at["level"], "correct": correct, "status": sta,
                                  "after": mu.get("after"), "change": mu.get("change_kind")})
            check("K2b 通过真实作答 API 构造学情：查找答错（薄弱），其余先修答对（掌握）",
                  lookup_uid is not None and len(simulated) == len(kd0.get("ancestors_checked", []))
                  and all(s["status"] == 200 and s["change"] == "updated" for s in simulated),
                  simulated)
            st, kd1 = req("GET", f"/api/courses/{kcid}/tasks/{kt['id']}/diagnosis")
            primary = kd1.get("primary_hypothesis") if isinstance(kd1, dict) else None
            rc1 = kd1.get("root_causes", []) if isinstance(kd1, dict) else []
            check("K3 学情诊断：首要根因是「查找」（low_mastery、1 跳直接先修、路径 哈希表→查找）并给出先修任务与探测建议",
                  st == 200 and primary is not None and primary.get("unit_title") == "查找"
                  and "low_mastery" in (primary.get("signals") or []) and primary.get("hop") == 1
                  and primary.get("path") == ["哈希表", "查找"] and primary.get("suggested_task_id")
                  and "查找" in primary.get("suggested_probe", ""),
                  primary)
            check("K4 已掌握的其他先修不再列为根因，根因列表仅保留真实缺口「查找」",
                  len(rc1) == 1 and all(rc["unit_title"] == "查找" for rc in rc1),
                  [(rc["unit_title"], rc["signals"], rc["mastery_at_update"]) for rc in rc1])
            check("K5 诊断计划包含先诊断→巩固查找→回到目标任务的步骤",
                  any("查找" in s for s in kd1.get("plan", [])) and any("哈希表" in s for s in kd1.get("plan", [])),
                  kd1.get("plan"))
            st, kcorr = req("POST", f"/api/courses/{kcid}/memory/correct",
                            {"unit_id": lookup_uid, "dimension": "understand", "mastery": 0.88, "reason": "K 诊断测试：确认查找已掌握", "source": "teacher"})
            st, kd2 = req("GET", f"/api/courses/{kcid}/tasks/{kt['id']}/diagnosis")
            check("K6 人工补齐先修后再次诊断：无先修根因（primary=None），摘要转向当前单元内部原因",
                  kcorr.get("ok") is True and st == 200 and kd2.get("primary_hypothesis") is None and kd2.get("root_causes") == []
                  and "未发现明显先修缺口" in kd2.get("summary", ""),
                  {"corr": kcorr, "summary": kd2.get("summary") if isinstance(kd2, dict) else kd2})
            st1, _ = req("GET", f"/api/courses/{kcid}/tasks/999999/diagnosis")
            st2, _ = req("GET", "/api/courses/999999/tasks/1/diagnosis")
            check("K7 诊断接口错误处理：不存在任务 / 不存在课程 → 404", st1 == 404 and st2 == 404, (st1, st2))
            st, kd_del = req("DELETE", f"/api/courses/{kcid}")
            check("K8 清理诊断测试课程", st == 200 and kd_del.get("deleted") is True, (st, kd_del))

        AUTH_TOKEN = old_token

        # ================================================================== #
        section("L. 账号认证、数据隔离与学习材料结构（V2 改进）")
        # ================================================================== #
        st, lc_course = req("POST", "/api/courses/from-samples", {
            "title": "L 账号与材料测试", "goal": "掌握栈并能应用", "depth": "understand",
            "time_budget_minutes": 200, "sample_files": ["教材A_数据结构理论.md"], "focus_topics": ["栈"],
        })
        l_cid = lc_course.get("id") if st == 200 else None
        st, lnext = req("GET", f"/api/courses/{l_cid}/next") if l_cid else (None, {})
        l_tid = (lnext.get("recommendation") or {}).get("task_id") if isinstance(lnext, dict) else None
        st, lmat = req("GET", f"/api/courses/{l_cid}/tasks/{l_tid}/material") if (l_cid and l_tid) else (None, {})
        secs = lmat.get("sections") or [] if isinstance(lmat, dict) else []
        sec_ids = {sec.get("id") for sec in secs}
        concept_sec = next((sec for sec in secs if sec.get("id") == "concept"), {})
        check("L1 学习材料为结构化讲义：定义/概念精讲/关键要点/示例/常见误区/自我检查分节清晰",
              st == 200 and lmat.get("material_version") == "v2"
              and {"definition", "concept", "points", "example", "pitfalls", "check"} <= sec_ids,
              {"st": st, "sections": sorted(sec_ids), "version": lmat.get("material_version") if isinstance(lmat, dict) else None})
        exp_text = lmat.get("explanation") or "" if isinstance(lmat, dict) else ""
        check("L2 概念精讲具备可学习内容（多段、≥260 字、≥3 要点），并与学情提示/推荐依据分离",
              len(exp_text) >= 260 and len(lmat.get("concept_paragraphs") or []) >= 3
              and len(lmat.get("key_point_items") or []) >= 3
              and len(concept_sec.get("paragraphs") or []) >= 3
              and "掌握度" not in exp_text and "首次学习本节" not in exp_text
              and bool(lmat.get("action_note")) and "掌握度" in lmat.get("action_note", "")
              and bool(lmat.get("citations")),
              {"len": len(exp_text), "paras": len(lmat.get("concept_paragraphs") or []) if isinstance(lmat, dict) else None,
               "points": len(lmat.get("key_point_items") or []) if isinstance(lmat, dict) else None})
        st, lread = req("GET", f"/api/courses/{l_cid}/tasks/{l_tid}/reading") if (l_cid and l_tid) else (None, {})
        lsrcs = lread.get("sources") or [] if isinstance(lread, dict) else []
        lfirst = lsrcs[0] if lsrcs else {}
        lparas = lfirst.get("paragraphs") or []
        ljoined = "\n".join(lparas)
        lsup = (lread.get("supplements") or {}) if isinstance(lread, dict) else {}
        check("L10 原文阅读接口：返回教材原文段落（来源/章节/页码）、术语与离线辅助要点，不调用 LLM",
              st == 200 and bool(lsrcs) and bool(lfirst.get("document_title")) and bool(lfirst.get("section"))
              and bool(lfirst.get("page")) and bool(lparas) and bool(ljoined.strip())
              and bool(lread.get("terms")) and bool(lsup.get("key_point_items")) and bool(lsup.get("example"))
              and bool(lread.get("action_note")) and bool((lread.get("meta") or {}).get("explain_modes")),
              {"st": st, "sources": len(lsrcs), "paras": len(lparas), "terms": len(lread.get("terms") or []) if isinstance(lread, dict) else 0})
        lfirst_chunk = lfirst.get("chunk_id")
        st_exp, lexp = req("POST", f"/api/courses/{l_cid}/tasks/{l_tid}/explain",
                           {"mode": "simple", "source_chunk_id": lfirst_chunk, "paragraph_index": 0}) if lsrcs else (None, {})
        check("L11 按需精讲（离线）：段落精讲返回 offline_guide、目标段落与引用，并明确标注未启用大模型",
              st_exp == 200 and lexp.get("explained_by") == "offline_guide" and lexp.get("cached") is False
              and (lexp.get("target") or {}).get("paragraph_index") == 0
              and (lexp.get("target") or {}).get("label") == "第 1 段"
              and len(lexp.get("explanation") or "") >= 80 and bool(lexp.get("takeaway"))
              and bool(lexp.get("citations")) and "离线" in lexp.get("note", "") and "未启用" in lexp.get("note", ""),
              {"st": st_exp, "by": lexp.get("explained_by") if isinstance(lexp, dict) else lexp,
               "target": lexp.get("target") if isinstance(lexp, dict) else None})
        st_sel, lsel = req("POST", f"/api/courses/{l_cid}/tasks/{l_tid}/explain",
                           {"mode": "example", "selection": "栈"}) if (l_cid and l_tid) else (None, {})
        st_badm, _ = req("POST", f"/api/courses/{l_cid}/tasks/{l_tid}/explain", {"mode": "bogus"}) if (l_cid and l_tid) else (None, None)
        st_badp, _ = req("POST", f"/api/courses/{l_cid}/tasks/{l_tid}/explain",
                         {"mode": "simple", "source_chunk_id": lfirst_chunk, "paragraph_index": 9999}) if lsrcs else (None, None)
        check("L12 按需精讲：选中片段可按模式生成；非法模式/越界段落 → 400",
              st_sel == 200 and (lsel.get("target") or {}).get("is_selection") is True
              and lsel.get("mode_zh") == "举个例子" and len(lsel.get("explanation") or "") >= 30
              and st_badm == 400 and st_badp == 400,
              {"sel": st_sel, "sel_by": lsel.get("explained_by") if isinstance(lsel, dict) else lsel,
               "mode": st_badm, "para": st_badp})
        st_noauth, _ = req("GET", "/api/courses", auth=False)
        st_badtok, _ = req("GET", "/api/courses", auth=False, headers={"Authorization": "Bearer invalid-token"})
        check("L3 未登录与无效 Token 访问受保护接口 → 401", st_noauth == 401 and st_badtok == 401, (st_noauth, st_badtok))
        st_dup, _ = req("POST", "/api/auth/register", {"username": "e2e_main", "password": "another123"}, auth=False)
        st_badlogin, _ = req("POST", "/api/auth/login", {"username": "e2e_main", "password": "wrong-pass"}, auth=False)
        st_weak, _ = req("POST", "/api/auth/register", {"username": "weak_user", "password": "123"}, auth=False)
        check("L4 重复用户名注册→409；错误密码登录→401；弱密码注册→400",
              st_dup == 409 and st_badlogin == 401 and st_weak == 400, (st_dup, st_badlogin, st_weak))
        luser = register_user("e2e_l_user", "隔离测试用户")
        lt = luser["token"]
        st, llist = req("GET", "/api/courses", token=lt)
        st_other, _ = req("GET", f"/api/courses/{l_cid}", token=lt)
        st_other_mat, _ = req("GET", f"/api/courses/{l_cid}/tasks/{l_tid}/material", token=lt)
        st_other_read, _ = req("GET", f"/api/courses/{l_cid}/tasks/{l_tid}/reading", token=lt)
        st_other_exp, _ = req("POST", f"/api/courses/{l_cid}/tasks/{l_tid}/explain", {"mode": "simple"}, token=lt)
        st_other_ans, _ = req("POST", f"/api/courses/{l_cid}/tasks/{l_tid}/question", token=lt)
        st_other_del, _ = req("DELETE", f"/api/courses/{l_cid}", token=lt)
        check("L5 账号数据隔离：新账号课程列表为空，查看/取材料/原文/精讲/出题/删除他人课程均 404",
              st == 200 and llist.get("courses") == [] and st_other == 404 and st_other_mat == 404
              and st_other_read == 404 and st_other_exp == 404
              and st_other_ans == 404 and st_other_del == 404,
              {"list": llist.get("courses") if isinstance(llist, dict) else llist,
               "get": st_other, "mat": st_other_mat, "read": st_other_read, "explain": st_other_exp,
               "q": st_other_ans, "del": st_other_del})
        st, lseed = req("POST", "/api/demo/seed", {"force": True}, token=lt)
        lseed_id = lseed.get("id") if st == 200 else None
        st_l, llist2 = req("GET", "/api/courses", token=lt) if lseed_id else (None, {})
        st_main_other, _ = req("GET", f"/api/courses/{lseed_id}") if lseed_id else (None, None)
        check("L6 新账号一键载入演示课程归属本人（12 任务），原账号不可见",
              st == 200 and lseed.get("task_count") == 12 and st_l == 200
              and [c["id"] for c in llist2.get("courses", [])] == [lseed_id] and st_main_other == 404,
              {"seed_id": lseed_id, "courses": [c.get("id") for c in llist2.get("courses", [])] if isinstance(llist2, dict) else None,
               "main_get": st_main_other})
        st, l_login = req("POST", "/api/auth/login", {"username": "e2e_l_user", "password": "e2e-pass-123"}, auth=False)
        lt2 = l_login.get("token") if st == 200 else None
        st_me, lme = req("GET", "/api/auth/me", token=lt2) if lt2 else (None, {})
        st_lo, _ = req("POST", "/api/auth/logout", token=lt2) if lt2 else (None, None)
        st_me2, _ = req("GET", "/api/auth/me", token=lt2) if lt2 else (None, None)
        st_old_me, _ = req("GET", "/api/auth/me", token=lt)
        check("L7 登录返回新会话；/auth/me 可用；退出后该会话失效而其他会话仍有效",
              st == 200 and st_me == 200 and (lme.get("user") or {}).get("username") == "e2e_l_user"
              and st_lo == 200 and st_me2 == 401 and st_old_me == 200,
              {"login": st, "me": st_me, "logout": st_lo, "after": st_me2, "other": st_old_me})
        st, demo_login = req("POST", "/api/auth/login", {"username": "demo", "password": "edutrace2026"}, auth=False)
        dt = demo_login.get("token") if st == 200 else None
        st_dm, dme = req("GET", "/api/auth/me", token=dt) if dt else (None, {})
        check("L8 内置演示账号（demo）可登录，/auth/me 标记 demo_account=true",
              st == 200 and (demo_login.get("user") or {}).get("id") == 1 and st_dm == 200 and dme.get("demo_account") is True,
              {"st": st, "uid": (demo_login.get("user") or {}).get("id") if isinstance(demo_login, dict) else None, "me": st_dm})
        st, l_del = req("DELETE", f"/api/courses/{l_cid}") if l_cid else (None, {})
        st2, l_del2 = req("DELETE", f"/api/courses/{lseed_id}", token=lt) if lseed_id else (None, {})
        check("L9 清理 L 组测试课程（原账号课程 + 新账号演示课程）",
              st == 200 and st2 == 200 and l_del.get("deleted") is True and l_del2.get("deleted") is True, (st, st2))


    finally:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        server_log.close()
        for _ in range(8):
            try:
                shutil.rmtree(DATA_DIR)
                break
            except Exception:
                time.sleep(0.4)

    passed = sum(1 for r in RESULTS if r["ok"])
    failed = [r for r in RESULTS if not r["ok"]]
    print(f"\n================ API E2E SUMMARY: {passed}/{len(RESULTS)} passed, {len(failed)} failed ================", flush=True)
    for r in failed:
        print("FAILED:", r["name"], "::", r["detail"])
    out_path = ROOT / "docs" / "e2e_check_results.json"
    out_path.write_text(json.dumps({"passed": passed, "total": len(RESULTS), "results": RESULTS}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if not failed else 1


def _bkt_local(before: float, score: float, r: float) -> float:
    r = max(0.05, min(1.0, r))
    m = max(0.02, min(0.98, before))
    lr = max(1e-6, (0.9 * score + 0.1 * (1 - score)) / (0.2 * score + 0.8 * (1 - score))) ** r
    odds = (m / (1 - m)) * lr
    post = odds / (1 + odds)
    return post + (1 - post) * 0.05 * r


def _replay_check():
    """仅用 memory_updated 事件重放掌握度变化与声明版本，验证事件日志可独立重建状态。"""
    claims = {r["id"]: r for r in q("SELECT id, unit_id, dimension, version, mastery FROM memory_claims")}
    claim_mastery = {(r["unit_id"], r["dimension"], r["version"]): float(r["mastery"] or 0.0) for r in claims.values()}
    evs = q("SELECT id, unit_id, payload FROM learning_events WHERE event_type='memory_updated' ORDER BY id")
    groups = {}
    issues = []
    checked = 0
    for e in evs:
        try:
            p = json.loads(e["payload"] or "{}")
        except Exception:
            p = {}
        key = (p.get("unit_id", e["unit_id"]), p.get("dimension"))
        groups.setdefault(key, []).append((e["id"], p))
    for key, items in groups.items():
        prev = 0.30
        last_ver = 0
        for eid, p in items:
            b = float((p.get("before") or {}).get("mastery", 0.0))
            a = float((p.get("after") or {}).get("mastery", 0.0))
            cid = p.get("claim_id")
            c = claims.get(int(cid)) if cid is not None else None
            # 允许基线：此前的 memory_updated 事件之后值；或同一状态上一版本声明（迁移/人工修正会改变起点）
            allowed = prev
            if c is not None:
                allowed = max(allowed, claim_mastery.get((key[0], key[1], c["version"] - 1), 0.0))
            if b > allowed + 0.004:
                issues.append(f"event#{eid}: before {b:.4f} > 允许基线 {allowed:.4f}")
            change = p.get("change_kind") or "updated"
            score = float(p.get("score", 0.0))
            r = float(p.get("reliability", 0.0))
            if change in {"updated", "conflict_confirmed", "conflict_false_alarm"}:
                exp = _bkt_local(b, score, r)
            elif change == "conflict_opened":
                exp = _bkt_local(b, score, r * 0.25)
            elif change == "conflict_pending":
                exp = max(0.0, min(1.0, b + 0.15 * r * (score - b)))
            else:
                exp = a
            if abs(exp - a) > 0.004:
                issues.append(f"event#{eid}: 重放 after={exp:.4f} 与记录 {a:.4f} 不一致（{change}）")
            cid = p.get("claim_id")
            if cid is not None:
                c2 = claims.get(int(cid))
                if not c2 or c2["unit_id"] != key[0] or c2["dimension"] != key[1]:
                    issues.append(f"event#{eid}: claim#{cid} 不存在或归属不符")
                elif c2["version"] <= last_ver:
                    issues.append(f"event#{eid}: 声明版本未递增（v{c2['version']} <= v{last_ver}）")
                else:
                    last_ver = c2["version"]
            prev = a
            checked += 1
    return (len(issues) == 0 and checked > 0, checked, "; ".join(issues[:5]))


if __name__ == "__main__":
    sys.exit(main())
