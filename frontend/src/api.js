// The built page is served by the backend itself, so it needs no address.
const API_BASE = import.meta.env.DEV ? import.meta.env.VITE_API_BASE || "http://localhost:8000" : "";

async function send(path, options) {
  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      ...options,
    });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new Error("Can't reach Wayfarer. Check that the backend is running, then try again.");
  }
  if (!res.ok) {
    const detail = (await res.json().catch(() => null))?.detail;
    const message = typeof detail === "string" ? detail : `Wayfarer couldn't complete that (error ${res.status}).`;
    throw Object.assign(new Error(message), { status: res.status });
  }
  return res;
}

async function request(path, options = {}) {
  const res = await send(path, options);
  if (res.status === 204) return null;
  return res.json();
}

export const api = {
  health: () => request("/api/health"),
  login: (password) => request("/api/login", { method: "POST", body: JSON.stringify({ password }) }),
  listSessions: () => request("/api/sessions"),
  createSession: (title) => request("/api/sessions", { method: "POST", body: JSON.stringify({ title }) }),
  getSession: (id) => request(`/api/sessions/${id}`),
  renameSession: (id, title) => request(`/api/sessions/${id}`, { method: "PATCH", body: JSON.stringify({ title }) }),
  deleteSession: (id) => request(`/api/sessions/${id}`, { method: "DELETE" }).catch((e) => {
    if (e.status !== 404) throw e; // already deleted
  }),
};

export async function streamChat(sessionId, message, onEvent, { signal, force = false, retry = false } = {}) {
  const res = await send("/api/chat/stream", {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId, message, force, retry }),
    signal,
  });
  await readEvents(res, onEvent);
}

// Rejoins a reply that is still being written. Repeats its events from the start.
export async function followChat(sessionId, onEvent) {
  await readEvents(await send(`/api/chat/${sessionId}/stream`), onEvent);
}

async function readEvents(res, onEvent) {
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let answered = false;

  while (true) {
    const { done, value } = await reader.read().catch((e) => {
      if (e.name === "AbortError") throw e;
      return { done: true };
    });
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const parts = buffer.split("\n\n");
    buffer = parts.pop();
    for (const part of parts) {
      const line = part.trim();
      if (!line.startsWith("data:")) continue;
      const jsonStr = line.slice(5).trim();
      if (!jsonStr) continue;
      try {
        const event = JSON.parse(jsonStr);
        answered ||= ["token", "error", "confirm_new_trip"].includes(event.type);
        onEvent(event);
      } catch {
        // ignore malformed chunk
      }
    }
  }
  if (!answered) {
    throw Object.assign(new Error("The connection was lost. Try again to see how far your plan got."), { cutOff: true });
  }
}
