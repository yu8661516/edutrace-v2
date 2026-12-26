import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { getJSON } from "./api";
import type { CourseDetail, CourseSummary } from "./types";

interface AppState {
  courses: CourseSummary[];
  loadingCourses: boolean;
  currentId: number | null;
  current: CourseDetail | null;
  loadingCurrent: boolean;
  selectCourse: (id: number | null) => void;
  refreshCourses: () => Promise<CourseSummary[]>;
  refreshCurrent: () => Promise<CourseDetail | null>;
  applyDetail: (detail: CourseDetail) => void;
}

const Ctx = createContext<AppState | null>(null);
const STORAGE_KEY = "edutrace.currentCourseId";

export function AppStateProvider({ children }: { children: React.ReactNode }) {
  const [courses, setCourses] = useState<CourseSummary[]>([]);
  const [loadingCourses, setLoadingCourses] = useState(false);
  const [currentId, setCurrentId] = useState<number | null>(() => {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const n = raw ? Number(raw) : NaN;
    return Number.isFinite(n) && n > 0 ? n : null;
  });
  const [current, setCurrent] = useState<CourseDetail | null>(null);
  const [loadingCurrent, setLoadingCurrent] = useState(false);

  const selectCourse = useCallback((id: number | null) => {
    setCurrentId(id);
    if (id) window.localStorage.setItem(STORAGE_KEY, String(id));
    else window.localStorage.removeItem(STORAGE_KEY);
  }, []);

  const applyDetail = useCallback((detail: CourseDetail) => {
    setCurrent(detail);
    setCurrentId(detail.id);
    window.localStorage.setItem(STORAGE_KEY, String(detail.id));
  }, []);

  const refreshCourses = useCallback(async () => {
    setLoadingCourses(true);
    try {
      const data = await getJSON<{ courses: CourseSummary[] }>("/api/courses");
      setCourses(data.courses || []);
      return data.courses || [];
    } finally {
      setLoadingCourses(false);
    }
  }, []);

  const refreshCurrent = useCallback(async () => {
    if (!currentId) {
      setCurrent(null);
      return null;
    }
    setLoadingCurrent(true);
    try {
      const detail = await getJSON<CourseDetail>(`/api/courses/${currentId}`);
      setCurrent(detail);
      return detail;
    } catch {
      setCurrent(null);
      return null;
    } finally {
      setLoadingCurrent(false);
    }
  }, [currentId]);

  useEffect(() => {
    refreshCourses().catch(() => undefined);
  }, [refreshCourses]);

  useEffect(() => {
    refreshCurrent().catch(() => undefined);
  }, [refreshCurrent]);

  // 若本地记录失效（例如数据库重置），回退到最近的课程
  useEffect(() => {
    if (currentId && !loadingCurrent && current === null && courses.length > 0) {
      const exists = courses.some((c) => c.id === currentId);
      if (!exists) selectCourse(courses[0].id);
      else refreshCurrent().catch(() => undefined);
    }
  }, [courses, currentId, current, loadingCurrent, selectCourse, refreshCurrent]);

  const value = useMemo<AppState>(
    () => ({
      courses,
      loadingCourses,
      currentId,
      current,
      loadingCurrent,
      selectCourse,
      refreshCourses,
      refreshCurrent,
      applyDetail,
    }),
    [courses, loadingCourses, currentId, current, loadingCurrent, selectCourse, refreshCourses, refreshCurrent, applyDetail],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppState {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useApp 必须在 AppStateProvider 内使用");
  return ctx;
}
