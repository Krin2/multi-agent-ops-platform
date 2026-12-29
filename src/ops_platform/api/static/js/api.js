// Cliente de la API. El token vive en sessionStorage: se descarta al cerrar la pestaña.
const TOKEN_KEY = "ops.token";
const ROLE_KEY = "ops.role";

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail);
    this.status = status;
  }
}

export const session = {
  get token() {
    return sessionStorage.getItem(TOKEN_KEY);
  },
  get role() {
    return sessionStorage.getItem(ROLE_KEY);
  },
  set({ access_token, role }) {
    sessionStorage.setItem(TOKEN_KEY, access_token);
    sessionStorage.setItem(ROLE_KEY, role);
  },
  clear() {
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(ROLE_KEY);
  },
};

let onUnauthorized = () => {};
export function setUnauthorizedHandler(handler) {
  onUnauthorized = handler;
}

async function request(method, path, body) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network");
  }
  if (response.status === 401 && session.token) onUnauthorized();
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new ApiError(response.status, typeof data.detail === "string" ? data.detail : "error");
  }
  return response.json();
}

export const api = {
  login: (email, password) => request("POST", "/auth/login", { email, password }),
  demoAccounts: () => request("GET", "/auth/demo-accounts"),
  tasks: () => request("GET", "/tasks?limit=100"),
  task: (id) => request("GET", `/tasks/${id}`),
  me: () => request("GET", "/auth/me"),
  createTask: (query, language, conversationId) =>
    request("POST", "/tasks", { query, language, conversation_id: conversationId ?? null }),
  approve: (id, approved, comment) =>
    request("POST", `/tasks/${id}/approve`, { approved, comment }),
  kbStatus: () => request("GET", "/kb/status"),
  reindex: (force, language) => request("POST", "/kb/reindex", { force, language }),
};