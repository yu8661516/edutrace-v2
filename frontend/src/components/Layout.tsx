import { useEffect, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { getJSON } from "../api";
import { useApp } from "../store";

const NAV = [
  { to: "/create", label: "课程创建", icon: "＋", desc: "上传资料 · 构建图谱", step: "01" },
  { to: "/plan", label: "课程编排", icon: "▤", desc: "知识单元与学习任务", step: "02" },
  { to: "/graph", label: "知识地图", icon: "◉", desc: "图谱与掌握度叠加", step: "03" },
  { to: "/classroom", label: "智能课堂", icon: "▶", desc: "推荐 · 材料 · 练习", step: "04" },
  { to: "/learning", label: "学习中心", icon: "◈", desc: "进度 · 弱项 · 复习", step: "05" },
  { to: "/memory", label: "记忆管理", icon: "◫", desc: "声明 · 冲突 · 事件", step: "06" },
];

export default function Layout({ children }: { children: React.ReactNode }) {
  const { user, logout, courses, currentId, current, selectCourse, loadingCourses } = useApp();
  const navigate = useNavigate();
  const location = useLocation();
  const [llm, setLlm] = useState<any>(null);

  useEffect(() => {
    getJSON("/api/health")
      .then((h) => setLlm(h.llm))
      .catch(() => undefined);
  }, []);

  const needCourse = !["/create"].includes(location.pathname);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand" onClick={() => navigate("/create")}>
          <div className="brand-mark">ET</div>
          <div>
            <div className="brand-name">EduTrace</div>
            <div className="brand-sub">知识图谱 · 长期记忆 · 自适应教学</div>
          </div>
        </div>

        <nav className="nav">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}
            >
              <span className="nav-step">{n.step}</span>
              <span className="nav-icon">{n.icon}</span>
              <span className="nav-text">
                <span className="nav-label">{n.label}</span>
                <span className="nav-desc">{n.desc}</span>
              </span>
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-foot">
          <div className="engine-pill">
            <span className={`dot ${llm?.enabled ? "dot-on" : "dot-off"}`} />
            <div>
              <div className="engine-title">{llm?.enabled ? "LLM 增强模式" : "离线规则引擎"}</div>
              <div className="engine-sub">
                {llm?.enabled ? llm.model || "已配置大模型" : "未配置密钥，使用确定性启发式"}
              </div>
            </div>
          </div>
          <div className="version">EduTrace V2 · 郑州大学卓越工程师学院 选题六</div>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="topbar-left">
            <span className="crumb">当前课程</span>
            <select
              className="course-select"
              value={currentId ?? ""}
              onChange={(e) => {
                const v = e.target.value;
                selectCourse(v ? Number(v) : null);
                if (v && location.pathname === "/create") navigate("/plan");
              }}
            >
              <option value="">{loadingCourses ? "加载中…" : courses.length ? "— 请选择课程 —" : "— 暂无课程 —"}</option>
              {courses.map((c) => (
                <option key={c.id} value={c.id}>
                  #{c.id} {c.title}（{c.completed_tasks}/{c.task_count} 任务）
                </option>
              ))}
            </select>
            {current && (
              <span className={`badge status-${current.status}`}>
                {current.status === "ready" ? "已就绪" : current.status}
              </span>
            )}
          </div>
          <div className="topbar-right">
            <div className="user-chip" title={user?.email || ""}>
              <span className="user-avatar">{(user?.name || user?.username || "学").slice(0, 1)}</span>
              <span className="user-meta">
                <span className="user-name">{user?.name || user?.username}</span>
                <span className="user-sub">@{user?.username}</span>
              </span>
            </div>
            <button className="btn btn-ghost" onClick={() => navigate("/create")}>
              新建课程
            </button>
            <button
              className="btn btn-ghost"
              title="退出当前账号，返回登录页"
              onClick={() => {
                logout()
                  .then(() => navigate("/create"))
                  .catch(() => navigate("/create"));
              }}
            >
              退出登录
            </button>
          </div>
        </header>

        <main className="content">
          {needCourse && !currentId && !loadingCourses ? (
            <div className="empty-state">
              <div className="empty-icon">◌</div>
              <h2>还没有选中的课程</h2>
              <p>你可以上传自己的教材/课件创建课程，或一键载入内置的数据结构演示课程（含模拟学习历史）。</p>
              <p className="empty-sub">当前账号：{user?.name}（@{user?.username}）· 所有课程与学习记忆仅属于本账号</p>
              <button className="btn btn-primary" onClick={() => navigate("/create")}>
                去课程创建
              </button>
            </div>
          ) : (
            children
          )}
        </main>
      </div>
    </div>
  );
}
