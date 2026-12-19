// Thin wrapper around fetch: adds the login token and turns server errors into readable messages.
let token = sessionStorage.getItem("tok");
let onExpired = () => {};

export const setToken = (t) => {
  token = t;
  t ? sessionStorage.setItem("tok", t) : sessionStorage.removeItem("tok");
};
export const hasToken = () => !!token;
export const onSessionExpired = (fn) => (onExpired = fn);

export async function api(path, { json, method, body, raw } = {}) {
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  const opt = { headers, method: method || (json || body ? "POST" : "GET") };
  if (json) {
    opt.body = JSON.stringify(json);
    headers["Content-Type"] = "application/json";
  } else if (body) opt.body = body;
  const r = await fetch(path, opt);
  if (r.status === 401 && token) {
    onExpired();
    throw new Error("Your session expired. Sign in again.");
  }
  if (!r.ok) {
    let m = r.statusText;
    try { m = (await r.json()).detail || m; } catch { /* not JSON */ }
    throw new Error(typeof m === "string" ? m : "Request failed");
  }
  if (raw) return r;
  return r.headers.get("content-type")?.includes("json") ? r.json() : r;
}
