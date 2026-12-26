"""账号机制测试：注册 / 登录 / 会话撤销 / 数据隔离 / 演示账号。"""
from __future__ import annotations


def _register(client, username, password="pass1234", **extra):
    payload = {"username": username, "password": password, **extra}
    return client.post("/api/auth/register", json=payload)


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_register_login_me_logout_flow(anon_client):
    # 未登录访问受保护接口 -> 401
    r = anon_client.get("/api/courses")
    assert r.status_code == 401 and "登录" in r.json()["detail"]
    assert anon_client.get("/api/auth/me").status_code == 401

    # 参数校验
    assert _register(anon_client, "ab").status_code == 400  # 用户名过短
    assert _register(anon_client, "invalid name!").status_code == 400
    assert _register(anon_client, "valid_user", "123").status_code == 400  # 密码过短

    # 注册成功并自动登录
    r = _register(anon_client, "Alice_01", "secret123", name="爱丽丝", email="alice@example.com")
    assert r.status_code == 200, r.text
    data = r.json()
    token = data["token"]
    assert data["user"]["username"] == "alice_01"  # 用户名规范化为小写
    assert data["user"]["name"] == "爱丽丝" and data["user"]["email"] == "alice@example.com"
    assert data["expires_at"] and len(token) >= 32
    assert "password" not in r.text.lower()

    # 重复用户名（大小写不敏感）-> 409
    assert _register(anon_client, "alice_01", "another123").status_code == 409
    assert _register(anon_client, "ALICE_01", "another123").status_code == 409
    assert _register(anon_client, "bad_email", "secret123", email="not-an-email").status_code == 400

    # me
    me = anon_client.get("/api/auth/me", headers=_bearer(token)).json()
    assert me["user"]["id"] == data["user"]["id"] and me["user"]["name"] == "爱丽丝"
    assert me["demo_account"] is False

    # 错误密码 / 不存在用户 -> 401；正确登录 -> 新 token
    assert anon_client.post("/api/auth/login", json={"username": "alice_01", "password": "wrongpass"}).status_code == 401
    assert anon_client.post("/api/auth/login", json={"username": "no_such_user", "password": "secret123"}).status_code == 401
    r2 = anon_client.post("/api/auth/login", json={"username": "ALICE_01", "password": "secret123"})
    assert r2.status_code == 200 and r2.json()["token"] != token

    # 无效 token -> 401
    assert anon_client.get("/api/courses", headers=_bearer("invalid-token")).status_code == 401

    # 退出登录：当前 token 失效，另一会话仍可用
    rl = anon_client.post("/api/auth/logout", headers=_bearer(token))
    assert rl.status_code == 200 and rl.json()["ok"] is True
    assert anon_client.get("/api/auth/me", headers=_bearer(token)).status_code == 401
    assert anon_client.get("/api/auth/me", headers=_bearer(r2.json()["token"])).status_code == 200
    assert anon_client.post("/api/auth/logout", headers=_bearer(token)).status_code == 401


def test_each_account_has_isolated_courses_and_memory(anon_client):
    a = _register(anon_client, "user_a", "passaaaa").json()
    b = _register(anon_client, "user_b", "passbbbb").json()
    ta, tb = _bearer(a["token"]), _bearer(b["token"])

    # A 用内置样例创建课程
    r = anon_client.post(
        "/api/courses/from-samples",
        headers=ta,
        json={
            "title": "A 的栈课程",
            "goal": "掌握栈",
            "depth": "understand",
            "time_budget_minutes": 200,
            "sample_files": ["教材A_数据结构理论.md"],
            "focus_topics": ["栈"],
        },
    )
    assert r.status_code == 200, r.text
    cid = r.json()["id"]

    # A 能看到；B 看不到，且直接访问 A 的课程 / 子资源一律 404
    assert [c["id"] for c in anon_client.get("/api/courses", headers=ta).json()["courses"]] == [cid]
    assert anon_client.get("/api/courses", headers=tb).json()["courses"] == []
    for path in (
        f"/api/courses/{cid}",
        f"/api/courses/{cid}/graph",
        f"/api/courses/{cid}/next",
        f"/api/courses/{cid}/learning-center",
        f"/api/courses/{cid}/memory",
        f"/api/courses/{cid}/memory/events",
        f"/api/courses/{cid}/interventions",
    ):
        assert anon_client.get(path, headers=tb).status_code == 404, path
    assert anon_client.delete(f"/api/courses/{cid}", headers=tb).status_code == 404
    assert anon_client.post(f"/api/courses/{cid}/replan", headers=tb, json={"depth": "apply"}).status_code == 404
    assert anon_client.post(f"/api/courses/{cid}/ask", headers=tb, json={"question": "栈是什么"}).status_code == 404

    # 跨账号作答/修正同样被拒绝（404），且 A 的课程数据不变
    task_id = r.json()["tasks"][0]["id"]
    unit_id = r.json()["tasks"][0]["unit_id"]
    assert anon_client.get(f"/api/courses/{cid}/tasks/{task_id}/material", headers=tb).status_code == 404
    assert anon_client.post(f"/api/courses/{cid}/tasks/{task_id}/question", headers=tb).status_code == 404
    assert anon_client.post(f"/api/courses/{cid}/tasks/{task_id}/answer", headers=tb, json={"question_id": 1, "response": "A"}).status_code == 404
    assert anon_client.post(f"/api/courses/{cid}/memory/correct", headers=tb, json={"unit_id": unit_id, "dimension": "understand", "mastery": 0.9}).status_code == 404
    assert anon_client.post(f"/api/courses/{cid}/memory/forget", headers=tb, json={"unit_id": unit_id}).status_code == 404
    assert anon_client.get(f"/api/courses/{cid}", headers=ta).status_code == 200

    # B 自己创建/载入的演示课程属于 B，A 看不到
    seed = anon_client.post("/api/demo/seed", headers=tb, json={"force": True})
    assert seed.status_code == 200, seed.text
    bid = seed.json()["id"]
    assert seed.json()["task_count"] == 12
    assert [c["id"] for c in anon_client.get("/api/courses", headers=tb).json()["courses"]] == [bid]
    assert [c["id"] for c in anon_client.get("/api/courses", headers=ta).json()["courses"]] == [cid]
    assert anon_client.get(f"/api/courses/{bid}", headers=ta).status_code == 404

    # 同一账号重复 seed（force=false）幂等复用
    seed2 = anon_client.post("/api/demo/seed", headers=tb, json={"force": False})
    assert seed2.status_code == 200 and seed2.json()["id"] == bid and seed2.json()["seed"]["created"] is False


def test_demo_account_login_and_password_not_exposed(anon_client):
    # 内置演示账号（id=1）可直接登录；其课程数据独立于新注册账号
    r = anon_client.post("/api/auth/login", json={"username": "demo", "password": "edutrace2026"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["user"]["id"] == 1 and data["user"]["username"] == "demo"
    token = data["token"]
    me = anon_client.get("/api/auth/me", headers=_bearer(token)).json()
    assert me["demo_account"] is True
    assert "password_hash" not in str(me) and "pbkdf2" not in str(me)

    # 用户列表接口需要登录，且不暴露邮箱/密码哈希
    assert anon_client.get("/api/users").status_code == 401
    users = anon_client.get("/api/users", headers=_bearer(token)).json()["users"]
    assert any(u["username"] == "demo" for u in users)
    assert all("password_hash" not in u and "email" not in u for u in users)
