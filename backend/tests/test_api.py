"""API 端到端测试。"""
from __future__ import annotations

import io

from .conftest import SAMPLE_DIR


def _create_course(client, **overrides):
    payload = {
        "title": "API 测试课程",
        "goal": "系统掌握数据结构",
        "depth": "apply",
        "time_budget_minutes": 300,
        "sample_files": ["教材A_数据结构理论.md", "教材B_数据结构实践.md"],
        "focus_topics": ["栈"],
    }
    payload.update(overrides)
    return client.post("/api/courses/from-samples", json=payload)


def test_health_samples_and_empty_states(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok" and data["version"]
    assert data["llm"]["enabled"] is False and data["llm"]["mode"] == "heuristic"
    assert data["sample_count"] >= 4
    assert any(s["filename"].endswith("教材A_数据结构理论.md") for s in client.get("/api/samples").json()["samples"])
    assert client.get("/api/courses").json()["courses"] == []
    assert client.get("/api/courses/999").status_code == 404
    assert client.get("/api/courses/999/graph").status_code == 404


def test_demo_seed_endpoints(client):
    r = client.post("/api/demo/seed", json={"force": True})
    assert r.status_code == 200
    d = r.json()
    cid = d["id"]
    assert d["status"] == "ready" and d["seed"]["created"] is True and d["seed"]["simulated_answers"] >= 6
    assert d["task_count"] >= 8 and d["unit_count"] >= 10
    assert d["compile_report"]["feasible"] is True
    assert set(d["compile_report"]["target_unit_titles"]) == {"排序", "哈希表", "查找"}
    # 再次 seed 不重复创建
    r2 = client.post("/api/demo/seed", json={"force": False})
    assert r2.status_code == 200 and r2.json()["id"] == cid and r2.json()["seed"]["created"] is False

    nxt = client.get(f"/api/courses/{cid}/next").json()
    # 冲突单元存在 -> 首选诊断性提问
    assert nxt["recommendation"]["action"] == "DIAGNOSE"
    assert nxt["recommendation"]["state"]["conflict"] is True

    lc = client.get(f"/api/courses/{cid}/learning-center").json()
    assert lc["progress"]["conflict_count"] >= 1
    assert lc["progress"]["due_review_count"] >= 1
    assert lc["progress"]["weak_count"] >= 1
    assert lc["conflicts"]
    assert lc["recent_events"] and lc["recent_interventions"] is not None

    mem = client.get(f"/api/courses/{cid}/memory").json()
    assert mem["summary"]["conflict_count"] >= 1
    assert any(conf["conflict"] for conf in mem["conflicts"])
    disputed = [c for u in mem["units"] for c in u["claims"] if c["status"] == "disputed"]
    assert disputed and disputed[0]["version"] >= 2
    active_claims = [c for u in mem["units"] for c in u["claims"] if c["status"] == "active"]
    assert active_claims and all(c["evidence_event_ids"] for c in active_claims)

    graph = client.get(f"/api/courses/{cid}/graph").json()
    assert len(graph["nodes"]) > 50 and len(graph["edges"]) > 50
    assert graph["legend"]["node_types"] and graph["legend"]["relation_types"]
    unit_nodes = [n for n in graph["nodes"] if n["is_learning_unit"]]
    assert unit_nodes and all(n["sources"] for n in unit_nodes)
    assert any("mastery_by_dim" in n for n in graph["nodes"] if n["is_learning_unit"])


def test_full_learning_loop_and_memory_management(client):
    r = _create_course(client)
    assert r.status_code == 200, r.text
    d = r.json()
    cid = d["id"]
    assert d["status"] == "ready" and d["task_count"] >= 2
    assert d["compile_report"]["target_unit_titles"] == ["栈"]
    assert d["documents"] and len(d["documents"]) == 2
    assert all(doc["status"] == "indexed" for doc in d["documents"])
    assert d["compile_report"]["warnings"] == [] or d["compile_report"]["feasible"] is True
    lists = client.get("/api/courses?user_id=1").json()["courses"]
    assert len(lists) == 1 and lists[0]["id"] == cid

    # 推荐 -> 任务详情
    nxt = client.get(f"/api/courses/{cid}/next").json()
    task_id = nxt["recommendation"]["task_id"]
    assert nxt["recommendation"]["action"] == "INTRODUCE"
    task = client.get(f"/api/courses/{cid}/tasks/{task_id}").json()
    unit_title = task["unit"]["title"]
    assert task["id"] == task_id and unit_title
    assert task["recommendation"]["action"] == "INTRODUCE"
    assert client.get(f"/api/courses/{cid}/tasks/999999").status_code == 404

    # 教学材料
    mat = client.get(f"/api/courses/{cid}/tasks/{task_id}/material").json()
    assert mat["action"] == "INTRODUCE" and mat["citations"]
    assert mat["unit"]["title"] == unit_title
    assert client.get(f"/api/courses/{cid}/tasks/{task_id}/material?action=BAD").status_code == 400

    # 出题 -> 错误作答 -> 记忆更新 + 记忆事件
    q = client.post(f"/api/courses/{cid}/tasks/{task_id}/question").json()
    assert q["question_type"] in {"single_choice", "fill_blank"}
    assert "answer" not in q and "rubric" not in q
    wrong = "Z" if q["question_type"] == "single_choice" else "完全无关的答案"
    ans = client.post(f"/api/courses/{cid}/tasks/{task_id}/answer", json={"question_id": q["id"], "response": wrong})
    assert ans.status_code == 200
    a = ans.json()
    assert a["evaluation"]["score"] == 0.0 and a["evaluation"]["requires_review"] is False
    assert a["memory_updates"][0]["after"]["mastery"] < 0.3
    assert a["next"]["action"] in {"REMEDIATE", "EXPLAIN", "DEMONSTRATE"}
    assert a["task_status"] == "in_progress"
    assert a["correct_answer"] is not None

    # 空白答案被拒绝 / 跨任务题目 id 被拒绝
    assert client.post(f"/api/courses/{cid}/tasks/{task_id}/answer", json={"question_id": q["id"], "response": "  "}).status_code == 400
    assert client.post(f"/api/courses/{cid}/tasks/{task_id}/answer", json={"question_id": 99999, "response": "x"}).status_code == 400

    # 问答
    ask = client.post(f"/api/courses/{cid}/ask", json={"question": "栈的后进先出是什么意思？"}).json()
    assert ask["answer"] and ask["citations"] and ask["mode"] == "extractive"
    assert "记忆" in ask or ask["memory_note"] is not None
    assert client.post(f"/api/courses/{cid}/ask", json={"question": "  "}).status_code == 400

    # 记忆管理：事件列表、人工修正（新版本声明）、遗忘
    events = client.get(f"/api/courses/{cid}/memory/events?limit=10").json()
    assert events["total"] >= 4 and len(events["events"]) <= 10
    filtered = client.get(f"/api/courses/{cid}/memory/events?event_type=answer_submitted").json()
    assert filtered["total"] == 1
    unit_id = task["unit"]["id"]
    corr = client.post(f"/api/courses/{cid}/memory/correct", json={"unit_id": unit_id, "dimension": "understand", "mastery": 0.88, "reason": "教师复核"})
    assert corr.status_code == 200 and corr.json()["mastery"] == 0.88 and corr.json()["claim_version"] >= 2
    assert client.post(f"/api/courses/{cid}/memory/correct", json={"unit_id": unit_id, "dimension": "bad", "mastery": 0.5}).status_code == 400
    assert client.post(f"/api/courses/{cid}/memory/correct", json={"unit_id": unit_id, "dimension": "understand", "mastery": 1.5}).status_code == 400
    mem = client.get(f"/api/courses/{cid}/memory").json()
    claims = [c for u in mem["units"] if u["unit_id"] == unit_id for c in u["claims"] if c["dimension"] == "understand"]
    versions = sorted(c["version"] for c in claims)
    assert len(versions) >= 2 and max(versions) == corr.json()["claim_version"]
    active = [c for c in claims if c["status"] == "active"]
    assert len(active) == 1 and active[0]["meta"]["kind"] == "manual_correction"
    fr = client.post(f"/api/courses/{cid}/memory/forget", json={"unit_id": unit_id, "dimension": "understand"})
    assert fr.status_code == 200 and fr.json()["removed"]
    assert client.post(f"/api/courses/{cid}/memory/forget", json={"unit_id": 99999}).status_code == 404

    # 上传文件接口
    buf = io.BytesIO((SAMPLE_DIR / "教材D_经济学原理.md").read_bytes())
    r = client.post(
        f"/api/courses",
        data={"title": "上传经济学", "goal": "理解弹性", "depth": "understand", "time_budget_minutes": 120, "focus_topics": "弹性"},
        files=[("files", ("经济学.md", buf, "text/markdown"))],
    )
    assert r.status_code == 200, r.text
    up = r.json()
    assert up["task_count"] >= 1 and any(u["title"] == "弹性" for u in up["units"])
    assert any(t["category"] == "core" for t in up["tasks"])

    # 错误上传
    r = client.post("/api/courses", data={"title": "空文件"}, files=[("files", ("empty.md", b"", "text/markdown"))])
    assert r.status_code == 400
    r = client.post("/api/courses/from-samples", json={"title": "坏样例", "sample_files": ["不存在.md"]})
    assert r.status_code == 400

    # 非法深度 / 预算校验
    r = client.post("/api/courses/from-samples", json={"title": "坏深度", "sample_files": ["教材A_数据结构理论.md"], "depth": "bogus"})
    assert r.status_code == 400 and "深度" in r.text
    r = client.post(
        "/api/courses",
        data={"title": "坏深度上传", "depth": "bogus", "time_budget_minutes": 120},
        files=[("files", ("经济学.md", io.BytesIO((SAMPLE_DIR / "教材D_经济学原理.md").read_bytes()), "text/markdown"))],
    )
    assert r.status_code == 400 and "深度" in r.text

    # 重编排：非法参数被拒绝且不改动课程
    before = client.get(f"/api/courses/{cid}").json()
    r = client.post(f"/api/courses/{cid}/replan", json={"depth": "bogus"})
    assert r.status_code == 400 and "深度" in r.text
    r = client.post(f"/api/courses/{cid}/replan", json={"time_budget_minutes": 5})
    assert r.status_code == 400 and "预算" in r.text
    after = client.get(f"/api/courses/{cid}").json()
    assert after["depth"] == before["depth"] and after["time_budget_minutes"] == before["time_budget_minutes"]
    assert after["task_count"] == before["task_count"]

    # 重编排
    r = client.post(f"/api/courses/{cid}/replan", json={"depth": "analyze", "time_budget_minutes": 600, "focus_topics": ["栈"]})
    assert r.status_code == 200
    rep = r.json()
    assert rep["compile_report"]["depth"] == "analyze" and rep["replan_report"]["feasible"] is True
    assert any(t["level"] == "analyze" for t in rep["tasks"])
    # 之前进行中的 understand 任务状态被保留
    assert any(t["level"] == "understand" and t["status"] in {"in_progress", "completed"} for t in rep["tasks"])

    # 删除课程
    r = client.delete(f"/api/courses/{up['id']}")
    assert r.status_code == 200 and r.json()["deleted"] is True
    assert client.get(f"/api/courses/{up['id']}").status_code == 404
    assert len(client.get("/api/courses").json()["courses"]) == 1
    # 上传的源文件随课程一并清理，不留孤立文件
    from edutrace.config import UPLOAD_DIR

    assert not list(UPLOAD_DIR.glob(f"course{up['id']}_*"))


def test_conflict_flow_via_api(client):
    """高掌握后连续两次失败 -> 冲突待诊断；再次失败 -> 冲突解除。"""
    r = _create_course(client, title="冲突课程", focus_topics=["栈"], depth="understand", time_budget_minutes=300)
    assert r.status_code == 200, r.text
    d = r.json()
    cid = d["id"]
    nxt = client.get(f"/api/courses/{cid}/next").json()["recommendation"]
    task_id = nxt["task_id"]
    unit_id = nxt["task"]["unit_id"]
    assert nxt["action"] == "INTRODUCE"
    # 答对第一次：通过 fill_blank / single_choice 的正确答案完成
    q1 = client.post(f"/api/courses/{cid}/tasks/{task_id}/question").json()
    from edutrace.db import SessionLocal
    from edutrace.models import Assessment

    s = SessionLocal()
    try:
        a = s.get(Assessment, q1["id"])
        if q1["question_type"] == "single_choice":
            right = a.answer["key"]
        elif q1["question_type"] == "fill_blank":
            right = a.answer["accepted"][0]
        else:
            right = ""
    finally:
        s.close()
    r1 = client.post(f"/api/courses/{cid}/tasks/{task_id}/answer", json={"question_id": q1["id"], "response": right}).json()
    assert r1["evaluation"]["score"] >= 0.7
    assert r1["memory_updates"][0]["state"]["mastery"] > 0.4
    assert r1["next"]["action"] != "COMPLETE"

    # 第二次答错（高可靠）-> 打开冲突
    q2 = client.post(f"/api/courses/{cid}/tasks/{task_id}/question").json()
    wrong = "Z" if q2["question_type"] == "single_choice" else "完全错误的答案"
    r2 = client.post(f"/api/courses/{cid}/tasks/{task_id}/answer", json={"question_id": q2["id"], "response": wrong}).json()
    assert r2["memory_updates"][0]["conflict_opened"] is True
    assert r2["next"]["action"] == "DIAGNOSE"
    mem = client.get(f"/api/courses/{cid}/memory").json()
    assert mem["summary"]["conflict_count"] == 1 and mem["conflicts"][0]["unit_id"] == unit_id
    assert mem["conflicts"][0]["disputed_claim"]["status"] == "disputed"

    # 第三次继续答错 -> 确认新状态（低掌握），冲突解除
    q3 = client.post(f"/api/courses/{cid}/tasks/{task_id}/question").json()
    wrong3 = "Z" if q3["question_type"] == "single_choice" else "仍然完全错误的答案"
    r3 = client.post(f"/api/courses/{cid}/tasks/{task_id}/answer", json={"question_id": q3["id"], "response": wrong3}).json()
    assert r3["memory_updates"][0]["conflict_resolved"] is True
    assert r3["memory_updates"][0]["change_kind"] == "conflict_confirmed"
    mem2 = client.get(f"/api/courses/{cid}/memory").json()
    assert mem2["summary"]["conflict_count"] == 0
    assert r3["next"]["action"] in {"REMEDIATE", "EXPLAIN", "DEMONSTRATE", "DIAGNOSE"}
