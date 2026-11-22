// All calls to the backend live here. The Vite dev server forwards /api/* to FastAPI.
const BASE = "/api";

export const getToken = () => localStorage.getItem("token");
export const setToken = (token) =>
  token ? localStorage.setItem("token", token) : localStorage.removeItem("token");

async function errorMessage(res) {
  try {
    const data = await res.json();
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) return data.detail.map((d) => d.msg).join("; ");
  } catch {
    /* response had no JSON body */
  }
  return res.statusText || "Request failed";
}

async function request(path, { method = "GET", json, form } = {}) {
  const headers = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let body;
  if (form) body = form; // FormData or URLSearchParams: the browser sets the content type
  else if (json) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  }

  const res = await fetch(BASE + path, { method, headers, body });
  if (res.status === 401 && token) {
    setToken(null); // token expired: go back to the login screen
    window.location.reload();
  }
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.status === 204 ? null : res.json();
}

export const api = {
  register: (email, password) => request("/auth/register", { method: "POST", json: { email, password } }),
  login: async (email, password) => {
    const data = await request("/auth/login", {
      method: "POST",
      form: new URLSearchParams({ username: email, password }),
    });
    setToken(data.access_token);
  },
  me: () => request("/auth/me"),
  listDocuments: () => request("/documents"),
  uploadDocument: (file) => {
    const form = new FormData();
    form.append("file", file);
    return request("/documents", { method: "POST", form });
  },
  deleteDocument: (id) => request(`/documents/${id}`, { method: "DELETE" }),
  usage: () => request("/usage"),
};

/**
 * Ask a question and receive the answer as a Server-Sent Events stream.
 * `on(eventName, data)` is called for: route, sources, token, done, error.
 * (EventSource cannot send an Authorization header, so we read the stream with fetch.)
 */
export async function streamAnswer(documentId, question, on, signal) {
  const res = await fetch(`${BASE}/ask/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${getToken()}` },
    body: JSON.stringify({ document_id: documentId, question }),
    signal,
  });
  if (!res.ok) throw new Error(await errorMessage(res));

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let end;
    while ((end = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) on(event, JSON.parse(data));
    }
  }
}
