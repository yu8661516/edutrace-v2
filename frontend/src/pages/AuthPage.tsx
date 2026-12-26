import { useState } from "react";
import { errText } from "../api";
import { useApp } from "../store";

type Mode = "login" | "register";

export default function AuthPage() {
  const { login, register } = useApp();
  const [mode, setMode] = useState<Mode>("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const switchMode = (next: Mode) => {
    setMode(next);
    setError(null);
    setPassword("");
    setConfirm("");
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setError(null);
    const u = username.trim();
    if (!u) {
      setError("请输入用户名");
      return;
    }
    if (!password) {
      setError("请输入密码");
      return;
    }
    if (mode === "register") {
      if (password.length < 6) {
        setError("密码至少 6 位");
        return;
      }
      if (password !== confirm) {
        setError("两次输入的密码不一致");
        return;
      }
    }
    setBusy(true);
    try {
      if (mode === "login") {
        await login(u, password);
      } else {
        await register({ username: u, password, name: name.trim(), email: email.trim() });
      }
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  };

  const fillDemo = () => {
    setMode("login");
    setUsername("demo");
    setPassword("edutrace2026");
    setError(null);
  };

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div className="auth-hero">
          <div className="auth-brand">
            <div className="brand-mark">ET</div>
            <div>
              <div className="auth-brand-name">EduTrace</div>
              <div className="auth-brand-sub">知识图谱 · 长期记忆 · 自适应教学</div>
            </div>
          </div>
          <h1 className="auth-title">每个学习者，一套独立的个性化学习方案</h1>
          <p className="auth-lead">
            创建自己的账号后，课程、学习材料、作答记录、长期记忆与推荐都将归属于你个人，互不干扰。
          </p>
          <ul className="auth-points">
            <li>
              <span>01</span>
              <div>
                <b>教材 → 知识图谱</b>
                <p>自动抽取单元与知识点、融合多本教材，并保留原文出处。</p>
              </div>
            </li>
            <li>
              <span>02</span>
              <div>
                <b>目标 → 课程编排</b>
                <p>按学习目标、认知深度与时间预算编译课程，先修关系清晰可查。</p>
              </div>
            </li>
            <li>
              <span>03</span>
              <div>
                <b>证据 → 长期记忆</b>
                <p>每次作答都会更新掌握状态；冲突、遗忘、巩固与先修根因诊断都有据可查。</p>
              </div>
            </li>
          </ul>
          <div className="auth-foot">EduTrace V2 · 郑州大学卓越工程师学院 · 选题六</div>
        </div>

        <div className="auth-panel">
          <div className="auth-tabs">
            <button type="button" className={mode === "login" ? "active" : ""} onClick={() => switchMode("login")}>
              登录
            </button>
            <button type="button" className={mode === "register" ? "active" : ""} onClick={() => switchMode("register")}>
              注册新账号
            </button>
          </div>

          <h2 className="auth-panel-title">{mode === "login" ? "欢迎回来" : "创建你的学习账号"}</h2>
          <p className="auth-panel-sub">
            {mode === "login"
              ? "登录后将进入你自己的课程空间与学习记忆。"
              : "用户名需为 3–24 位中英文、数字、下划线或连字符；密码至少 6 位。"}
          </p>

          <form className="auth-form" onSubmit={submit}>
            <div className="field">
              <label>用户名</label>
              <input
                className="input"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="例如：zhangsan"
                autoComplete="username"
                autoFocus
                maxLength={24}
              />
            </div>

            {mode === "register" && (
              <div className="field-row">
                <div className="field">
                  <label>显示名称（可选）</label>
                  <input
                    className="input"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="例如：张三"
                    maxLength={40}
                  />
                </div>
                <div className="field">
                  <label>邮箱（可选）</label>
                  <input
                    className="input"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="name@example.com"
                    autoComplete="email"
                    maxLength={120}
                  />
                </div>
              </div>
            )}

            <div className="field">
              <label>密码</label>
              <input
                className="input"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "login" ? "请输入密码" : "至少 6 位"}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
              />
            </div>

            {mode === "register" && (
              <div className="field">
                <label>确认密码</label>
                <input
                  className="input"
                  type="password"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  placeholder="再次输入密码"
                  autoComplete="new-password"
                />
              </div>
            )}

            {error && <div className="error-box">⚠ {error}</div>}

            <button className="btn btn-primary auth-submit" type="submit" disabled={busy}>
              {busy ? "请稍候…" : mode === "login" ? "登录并进入学习空间" : "注册并开始学习"}
            </button>
          </form>

          {mode === "login" ? (
            <div className="auth-demo">
              <div>
                <b>只是想来体验？</b> 可使用内置演示账号查看预置演示课程（所有访客共享该演示数据）。
              </div>
              <button type="button" className="btn btn-sm" onClick={fillDemo}>
                填入演示账号
              </button>
            </div>
          ) : (
            <div className="auth-demo">
              <div>
                <b>提示：</b> 注册后可到「课程创建」页点击「一键载入演示课程」，系统会在你的账号下生成一份带模拟学习历史的演示课程。
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
