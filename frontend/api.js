/* Thin client for the REST API. */
(() => {
  "use strict";

  const TOKEN_KEY = "rag-token";
  const NAME_KEY = "rag-user";

  const session = {
    get token() { return sessionStorage.getItem(TOKEN_KEY); },
    get user() { return sessionStorage.getItem(NAME_KEY); },
    save(token, user) {
      sessionStorage.setItem(TOKEN_KEY, token);
      sessionStorage.setItem(NAME_KEY, user);
    },
    clear() { sessionStorage.clear(); },
  };

  class ApiError extends Error {
    constructor(status, code, message, requestId) {
      super(message);
      Object.assign(this, { status, code, requestId });
    }
  }

  async function request(path, { method = "GET", json, form } = {}) {
    const headers = {};
    if (session.token) headers.Authorization = `Bearer ${session.token}`;
    if (json) headers["Content-Type"] = "application/json";
    let response;
    try {
      response = await fetch(path, { method, headers, body: json ? JSON.stringify(json) : form });
    } catch {
      throw new ApiError(0, "network_error", "Could not reach the server. Check your connection.");
    }
    if (response.status === 204) return null;
    // Platform errors (such as an oversized body) may not be JSON.
    const body = await response.json().catch(() => null);
    if (response.ok) return body;
    const error = body?.error;
    const fallback = response.status === 413 ? "The file is too large." : "The request failed.";
    if (response.status === 401 && session.token) {
      session.clear();
      window.dispatchEvent(new Event("session-expired"));
    }
    throw new ApiError(response.status, error?.code ?? "http_error", error?.message ?? fallback, error?.request_id);
  }

  window.api = {
    session,
    signup: (credentials) => request("/api/auth/signup", { method: "POST", json: credentials }),
    login: (credentials) => request("/api/auth/login", { method: "POST", json: credentials }),
    listDocuments: () => request("/api/documents"),
    deleteDocument: (id) => request(`/api/documents/${id}`, { method: "DELETE" }),
    uploadDocument(file) {
      const form = new FormData();
      form.append("file", file);
      return request("/api/documents/upload", { method: "POST", form });
    },
    ask: (body) => request("/api/chat/ask", { method: "POST", json: body }),
    metrics: () => request("/api/metrics"),
  };
})();
