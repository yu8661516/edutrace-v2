import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { clearToken, getJSON, getToken, postJSON, setToken } from "./api";
import type { AuthUser, CourseDetail, CourseSummary } from "./types";

interface RegisterInput {
  username: string;
  password: string;
  name?: string;
  email?: string;
}

interface AuthPayload {
  token: string;
  user: AuthUser;
}

interface AppState {
  user: AuthUser | null;
  authLoading: boolean;
  login: (username: string, password: string) => Promise<void>;
  register: (input: RegisterInput) => Promise<void>;
  logout: () => Promise<void>;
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
  const [user, setUser] = useState<AuthUser | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [courses, setCourses] = useState<CourseSummary[]>([]);
  const [loadingCourses, setLoadingCourses] = useState(false);
  const [currentId, setCurrentId] = useState<number | null>(() => {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const n = raw ? Number(raw) : NaN;
    return Number.isFinite(n) && n > 0 ? n : null;
  });
  const [current, setCurrent] = useState<CourseDetail | null>(null);
  const [loadingCurrent, setLoadingCurrent] = useState(false);

  const resetCourseState = useCallback(() => {
    setCurrent(null);
    setCourses([]);
    setCurrentId(null);
    window.localStorage.removeItem(STORAGE_KEY);
  }, []);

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

  // 首次加载：校验本地保存的 Bearer Token
  useEffect(() => {
    let cancelled = false;
    const token = getToken();
    if (!token) {
      setAuthLoading(false);
      return;
    }
    getJSON<{ user: AuthUser }>("/api/auth/me")
      .then((data) => {
        if (!cancelled) setUser(data.user);
      })
      .catch(() => {
        if (!cancelled) {
          clearToken();
          setUser(null);
        }
      })
      .finally(() => {
        if (!cancelled) setAuthLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // 任意接口返回 401（登录过期/被撤销）时统一退出
  useEffect(() => {
    const onUnauthorized = () => {
      clearToken();
      setUser(null);
      resetCourseState();
    };
    window.addEventListener("edutrace:unauthorized", onUnauthorized);
    return () => window.removeEventListener("edutrace:unauthorized", onUnauthorized);
  }, [resetCourseState]);

  const login = useCallback(async (username: string, password: string) => {
    const data = await postJSON<AuthPayload>("/api/auth/login", { username, password });
    resetCourseState();
    setToken(data.token);
    setUser(data.user);
  }, [resetCourseState]);

  const register = useCallback(async (input: RegisterInput) => {
    const payload = {
      username: input.username,
      password: input.password,
      name: input.name || "",
      email: input.email || "",
    };
    const data = await postJSON<AuthPayload>("/api/auth/register", payload);
    resetCourseState();
    setToken(data.token);
    setUser(data.user);
  }, [resetCourseState]);

  const logout = useCallback(async () => {
    try {
      if (getToken()) await postJSON("/api/auth/logout");
    } catch {
      /* 令牌已失效时也完成本地退出 */
    }
    clearToken();
    setUser(null);
    resetCourseState();
  }, [resetCourseState]);

  const refreshCourses = useCallback(async () => {
    if (!user) return [];
    setLoadingCourses(true);
    try {
      const data = await getJSON<{ courses: CourseSummary[] }>("/api/courses");
      setCourses(data.courses || []);
      return data.courses || [];
    } finally {
      setLoadingCourses(false);
    }
  }, [user]);

  const refreshCurrent = useCallback(async () => {
    if (!user || !currentId) {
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
  }, [user, currentId]);

  // 登录后加载该账号的课程列表
  useEffect(() => {
    if (user) refreshCourses().catch(() => undefined);
  }, [user, refreshCourses]);

  // 每次切换账号后的首次课程加载：若未选中课程，自动选中最近的一门（仅执行一次，避免覆盖手动清空）
  const didAutoSelect = useRef(false);
  useEffect(() => {
    didAutoSelect.current = false;
  }, [user?.id]);
  useEffect(() => {
    if (user && !didAutoSelect.current && !loadingCourses && courses.length > 0) {
      didAutoSelect.current = true;
      if (!currentId) selectCourse(courses[0].id);
    }
  }, [user, courses, loadingCourses, currentId, selectCourse]);

  useEffect(() => {
    if (user) refreshCurrent().catch(() => undefined);
  }, [user, refreshCurrent]);

  // 若本地记录失效（例如课程被删除或属于其他账号），回退到最近的课程
  useEffect(() => {
    if (!user) return;
    if (currentId && !loadingCurrent && current === null && courses.length > 0) {
      const exists = courses.some((c) => c.id === currentId);
      if (!exists) selectCourse(courses[0].id);
      else refreshCurrent().catch(() => undefined);
    }
  }, [user, courses, currentId, current, loadingCurrent, selectCourse, refreshCurrent]);

  const value = useMemo<AppState>(
    () => ({
      user,
      authLoading,
      login,
      register,
      logout,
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
    [user, authLoading, login, register, logout, courses, loadingCourses, currentId, current, loadingCurrent, selectCourse, refreshCourses, refreshCurrent, applyDetail],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppState {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useApp 必须在 AppStateProvider 内使用");
  return ctx;
}
