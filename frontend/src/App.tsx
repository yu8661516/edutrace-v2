import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { useApp } from "./store";
import AuthPage from "./pages/AuthPage";
import CreatePage from "./pages/CreatePage";
import PlanPage from "./pages/PlanPage";
import GraphPage from "./pages/GraphPage";
import ClassroomPage from "./pages/ClassroomPage";
import LearningPage from "./pages/LearningPage";
import MemoryPage from "./pages/MemoryPage";

export default function App() {
  const { user, authLoading } = useApp();

  if (authLoading) {
    return (
      <div className="auth-loading">
        <div className="brand-mark">ET</div>
        <div className="auth-loading-text">正在校验登录状态…</div>
      </div>
    );
  }

  if (!user) {
    return <AuthPage />;
  }

  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Navigate to="/create" replace />} />
        <Route path="/create" element={<CreatePage />} />
        <Route path="/plan" element={<PlanPage />} />
        <Route path="/graph" element={<GraphPage />} />
        <Route path="/classroom" element={<ClassroomPage />} />
        <Route path="/learning" element={<LearningPage />} />
        <Route path="/memory" element={<MemoryPage />} />
        <Route path="*" element={<Navigate to="/create" replace />} />
      </Routes>
    </Layout>
  );
}
