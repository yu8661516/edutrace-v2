import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import CreatePage from "./pages/CreatePage";
import PlanPage from "./pages/PlanPage";
import GraphPage from "./pages/GraphPage";
import ClassroomPage from "./pages/ClassroomPage";
import LearningPage from "./pages/LearningPage";
import MemoryPage from "./pages/MemoryPage";

export default function App() {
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
