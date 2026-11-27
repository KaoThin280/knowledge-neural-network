/* HTTP client for /api/v1 with JWT Bearer auth, automatic refresh, and OAuth2 callback parsing. */

const ACCESS_KEY = "knn_access_token";
const REFRESH_KEY = "knn_refresh_token";

function resolveApiBase() {
  const fromWindow = typeof window !== "undefined" ? window.KNN_API_BASE : "";
  const fromMeta =
    typeof document !== "undefined"
      ? document.querySelector('meta[name="knn-api-base"]')?.content
      : "";
  return String(fromWindow || fromMeta || "").trim().replace(/\/+$/, "");
}

export const API_BASE = resolveApiBase();

function resolveUrl(path) {
  if (API_BASE && typeof path === "string" && (path.startsWith("/api/") || path.startsWith("/mcp"))) {
    return `${API_BASE}${path}`;
  }
  return path;
}

export function getAccessToken() {
  return localStorage.getItem(ACCESS_KEY) || "";
}

export function getRefreshToken() {
  return localStorage.getItem(REFRESH_KEY) || "";
}

export function setTokens(accessToken, refreshToken) {
  if (accessToken) localStorage.setItem(ACCESS_KEY, accessToken);
  if (refreshToken) localStorage.setItem(REFRESH_KEY, refreshToken);
}

export function clearTokens() {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

export function consumeOAuthFragment() {
  if (!window.location.hash.startsWith("#oauth=")) return false;
  const raw = window.location.hash.slice("#oauth=".length);
  const params = new URLSearchParams(raw);
  const access = params.get("access_token");
  const refresh = params.get("refresh_token");
  if (access && refresh) {
    setTokens(access, refresh);
    history.replaceState(null, "", window.location.pathname);
    return true;
  }
  return false;
}

async function tryRefresh() {
  const refresh = getRefreshToken();
  if (!refresh) return false;
  const resp = await fetch(resolveUrl("/api/v1/auth/refresh"), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ refresh_token: refresh }),
  });
  if (!resp.ok) {
    clearTokens();
    return false;
  }
  const data = await resp.json();
  setTokens(data.access_token, data.refresh_token);
  return true;
}

export async function api(method, path, body, { retryAuth = true } = {}) {
  const headers = { Accept: "application/json" };
  const token = getAccessToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";

  const response = await fetch(resolveUrl(path), {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (response.status === 401 && retryAuth && getRefreshToken()) {
    const refreshed = await tryRefresh();
    if (refreshed) return api(method, path, body, { retryAuth: false });
  }

  const raw = await response.text();
  const data = raw ? JSON.parse(raw) : null;
  if (!response.ok) {
    const err = new Error(data?.error || `Lỗi HTTP ${response.status}`);
    err.status = response.status;
    err.code = data?.code || "error";
    throw err;
  }
  return data;
}
