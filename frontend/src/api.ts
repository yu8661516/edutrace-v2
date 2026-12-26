/** 与 FastAPI 后端通信的轻量封装（开发环境经 Vite 代理到 :8000）。 */

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

const TOKEN_KEY = "edutrace.authToken";

export function getToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string): void {
  try {
    window.localStorage.setItem(TOKEN_KEY, token);
  } catch {
    /* ignore */
  }
}

export function clearToken(): void {
  try {
    window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* ignore */
  }
}

function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const token = getToken();
  return token ? { ...extra, Authorization: `Bearer ${token}` } : extra;
}

function notifyIfUnauthorized(resp: Response, url: string): void {
  if (resp.status === 401 && !url.startsWith("/api/auth/login") && !url.startsWith("/api/auth/register")) {
    window.dispatchEvent(new Event("edutrace:unauthorized"));
  }
}

async function parse<T>(resp: Response, url = ""): Promise<T> {
  notifyIfUnauthorized(resp, url);
  const text = await resp.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!resp.ok) {
    let msg = `请求失败（HTTP ${resp.status}）`;
    if (data && typeof data === "object" && "detail" in data) {
      const d = (data as any).detail;
      if (typeof d === "string") msg = d;
      else if (Array.isArray(d)) msg = d.map((x) => x?.msg || JSON.stringify(x)).join("；");
      else msg = JSON.stringify(d);
    } else if (typeof data === "string" && data) {
      msg = data;
    }
    throw new ApiError(msg, resp.status);
  }
  return data as T;
}

export async function getJSON<T = any>(url: string): Promise<T> {
  const resp = await fetch(url, { headers: authHeaders({ Accept: "application/json" }) });
  return parse<T>(resp, url);
}

export async function postJSON<T = any>(url: string, body?: any): Promise<T> {
  const resp = await fetch(url, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json", Accept: "application/json" }),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return parse<T>(resp, url);
}

export async function delJSON<T = any>(url: string): Promise<T> {
  const resp = await fetch(url, { method: "DELETE", headers: authHeaders({ Accept: "application/json" }) });
  return parse<T>(resp, url);
}

export async function postForm<T = any>(url: string, form: FormData): Promise<T> {
  const resp = await fetch(url, { method: "POST", body: form, headers: authHeaders({ Accept: "application/json" }) });
  return parse<T>(resp, url);
}

export function errText(e: unknown): string {
  if (e instanceof Error) return e.message;
  return String(e);
}
