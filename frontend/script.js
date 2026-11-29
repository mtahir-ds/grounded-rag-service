/* React user interface (htm templates, no build step). */
(() => {
  "use strict";

  const { useState, useEffect, useRef, useCallback } = React;
  const html = htm.bind(React.createElement);
  const { api } = window;

  const MAX_QUESTION = 1000;
  const STATUS_LABELS = {
    answered: "Answered",
    not_found: "Not in documents",
    off_topic: "Off topic",
    refused: "Refused",
    no_documents: "No documents",
    blocked_output: "Blocked by output guardrail",
  };

  const describe = (error) =>
    error.status ? `${error.status} ${error.code}: ${error.message}` : error.message;
  const location = (source) =>
    [source.page && `page ${source.page}`, source.section].filter(Boolean).join(" · ") || "document";
  const size = (bytes) => (bytes < 1024 * 1024 ? `${Math.ceil(bytes / 1024)} KB` : `${(bytes / 1048576).toFixed(1)} MB`);

  function Alert({ kind = "error", children }) {
    return html`<div className=${`alert ${kind}`} role="alert">${children}</div>`;
  }

  function AuthScreen({ onSignedIn, notice }) {
    const [mode, setMode] = useState("login");
    const [username, setUsername] = useState("");
    const [password, setPassword] = useState("");
    const [error, setError] = useState("");
    const [busy, setBusy] = useState(false);

    async function submit(event) {
      event.preventDefault();
      setBusy(true);
      setError("");
      try {
        const credentials = { username, password };
        if (mode === "signup") await api.signup(credentials);
        const { access_token: token } = await api.login(credentials);
        api.session.save(token, username);
        onSignedIn(username);
      } catch (problem) {
        setError(describe(problem));
      } finally {
        setBusy(false);
      }
    }

    return html`
      <main className="auth">
        <form className="card" onSubmit=${submit}>
          <h1>Grounded RAG</h1>
          <p className="muted">Ask questions about your documents and get answers with sources.</p>
          <div className="tabs">
            ${["login", "signup"].map((name) => html`
              <button type="button" key=${name} className=${mode === name ? "active" : ""}
                onClick=${() => { setMode(name); setError(""); }}>
                ${name === "login" ? "Log in" : "Sign up"}
              </button>`)}
          </div>
          <label>Username
            <input value=${username} onChange=${(e) => setUsername(e.target.value)} required
              minLength="3" maxLength="32" pattern="[A-Za-z0-9_.\\-]+" autoComplete="username" />
          </label>
          <label>Password
            <input type="password" value=${password} onChange=${(e) => setPassword(e.target.value)}
              required minLength="8" maxLength="72"
              autoComplete=${mode === "login" ? "current-password" : "new-password"} />
          </label>
          ${notice && !error && html`<${Alert} kind="info">${notice}<//>`}
          ${error && html`<${Alert}>${error}<//>`}
          <button className="primary" disabled=${busy}>
            ${busy ? "Please wait…" : mode === "login" ? "Log in" : "Create account"}
          </button>
        </form>
      </main>`;
  }

  function Uploader({ onUploaded }) {
    const [results, setResults] = useState([]);
    const [busy, setBusy] = useState(false);
    const [dragging, setDragging] = useState(false);
    const input = useRef(null);

    async function upload(files) {
      if (!files.length) return;
      setBusy(true);
      setResults(files.map((file) => ({ name: file.name, text: "Processing…", kind: "info" })));
      // Files are uploaded in parallel; each reports its own result.
      await Promise.all(files.map(async (file, index) => {
        let result;
        try {
          const doc = await api.uploadDocument(file);
          const flagged = doc.flagged_chunks
            ? ` ${doc.flagged_chunks} chunk(s) contain instruction-like text, treated as data only.` : "";
          result = { kind: flagged ? "warning" : "success", text: `201 Added (${doc.chunk_count} chunks).${flagged}` };
        } catch (problem) {
          result = { kind: "error", text: describe(problem) };
        }
        setResults((all) => all.map((item, i) => (i === index ? { name: file.name, ...result } : item)));
      }));
      setBusy(false);
      input.current.value = "";
      onUploaded();
    }

    return html`
      <section className="card">
        <h2>Upload</h2>
        <label className=${`dropzone ${dragging ? "dragging" : ""}`}
          onDragOver=${(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave=${() => setDragging(false)}
          onDrop=${(e) => { e.preventDefault(); setDragging(false); upload([...e.dataTransfer.files]); }}>
          <strong>${busy ? "Uploading…" : "Drop files or click to browse"}</strong>
          <span className="muted">PDF, DOCX, PPTX, TXT, MD · up to 4 MB</span>
          <input ref=${input} type="file" multiple disabled=${busy}
            onChange=${(e) => upload([...e.target.files])} />
        </label>
        ${results.map((r, i) => html`<${Alert} key=${i} kind=${r.kind}><b>${r.name}</b> ${r.text}<//>`)}
      </section>`;
  }

  function DocumentList({ documents, selected, onToggle, onDelete, loading }) {
    return html`
      <section className="card">
        <h2>Your documents <span className="count">${documents.length}</span></h2>
        ${loading && html`<p className="muted">Loading…</p>`}
        ${!loading && !documents.length && html`<p className="muted">Nothing uploaded yet.</p>`}
        ${documents.length > 0 && html`<p className="muted small">Tick documents to search only those.</p>`}
        <ul className="documents">
          ${documents.map((doc) => html`
            <li key=${doc.document_id}>
              <input type="checkbox" aria-label=${`Search only ${doc.file_name}`}
                checked=${selected.includes(doc.document_id)} onChange=${() => onToggle(doc.document_id)} />
              <div>
                <span className="name">${doc.file_name}</span>
                <span className="muted small">
                  ${doc.file_type.toUpperCase()} · ${size(doc.size_bytes)} · ${doc.chunk_count} chunks
                  ${doc.page_count ? ` · ${doc.page_count} pages` : ""}
                </span>
                ${doc.flagged_chunks > 0 && html`<span className="badge warning">flagged content</span>`}
              </div>
              <button className="danger" onClick=${() => onDelete(doc)}>Delete</button>
            </li>`)}
        </ul>
      </section>`;
  }

  /* Turn [n] markers into buttons that jump to the matching chunk. */
  function CitedText({ text, onCite }) {
    return text.split(/(\[\d+\])/).map((part, index) => {
      const match = part.match(/^\[(\d+)\]$/);
      return match
        ? html`<button key=${index} className="cite" onClick=${() => onCite(Number(match[1]))}>${match[1]}</button>`
        : part;
    });
  }

  function Exchange({ item }) {
    const [open, setOpen] = useState(true);
    const [active, setActive] = useState(null);
    const chunks = useRef({});
    const { question, response, error } = item;

    function cite(marker) {
      setOpen(true);
      setActive(marker);
      requestAnimationFrame(() => chunks.current[marker]?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
    }

    return html`
      <article className="card exchange">
        <h3 dir="auto">${question}</h3>
        ${!response && !error && html`<p className="muted pulse">Searching your documents…</p>`}
        ${error && html`<${Alert}>${error}<//>`}
        ${response && html`
          <span className=${`badge ${response.answered ? "success" : "warning"}`}>
            ${STATUS_LABELS[response.status] ?? response.status}
          </span>
          <p className="answer" dir="auto"><${CitedText} text=${response.answer} onCite=${cite} /></p>
          ${response.warnings.map((w) => html`<${Alert} key=${w} kind="warning">${w}<//>`)}
          ${response.citations.length > 0 && html`
            <div className="citations">
              <h4>Sources</h4>
              ${response.citations.map((c) => html`
                <button key=${c.chunk_id} onClick=${() => cite(c.marker)}>
                  [${c.marker}] ${c.file_name} · ${location(c)}
                </button>`)}
            </div>`}
          <button className="toggle" aria-expanded=${open} onClick=${() => setOpen(!open)}>
            ${open ? "▾" : "▸"} Retrieved chunks: ${response.chunk_count}
          </button>
          ${open && html`
            <ol className="chunks">
              ${response.retrieved_chunks.map((c) => html`
                <li key=${c.chunk_id} ref=${(node) => { chunks.current[c.marker] = node; }}
                  className=${active === c.marker ? "active" : ""}>
                  <header>
                    <b>[${c.marker}] ${c.file_name}</b>
                    <span className="muted small">${location(c)} · chunk ${c.position + 1}</span>
                    ${c.cited && html`<span className="badge success">cited</span>`}
                    <span className="score" title="Cosine similarity">score ${c.score.toFixed(4)}</span>
                  </header>
                  <div className="bar"><div style=${{ width: `${Math.max(0, Math.min(1, c.score)) * 100}%` }}></div></div>
                  <p dir="auto">${c.text}</p>
                </li>`)}
            </ol>`}
          <p className="muted small">
            ${response.model ? `Model: ${response.model} · ` : ""}
            Tokens: ${response.usage.input_tokens} in, ${response.usage.output_tokens} out ·
            ${Object.entries(response.timings_ms).map(([step, ms]) => ` ${step} ${ms} ms`).join(" ·")}
          </p>`}
      </article>`;
  }

  function AskPanel({ selected }) {
    const [question, setQuestion] = useState("");
    const [topK, setTopK] = useState(5);
    const [history, setHistory] = useState([]);
    const [busy, setBusy] = useState(false);

    async function submit(event) {
      event.preventDefault();
      const text = question.trim();
      if (busy) return;
      const id = Date.now();
      const update = (patch) => setHistory((all) => all.map((i) => (i.id === id ? { ...i, ...patch } : i)));
      setHistory((all) => [{ id, question: text || "(empty question)" }, ...all]);
      setBusy(true);
      try {
        const body = { question: text, top_k: topK };
        if (selected.length) body.document_ids = selected;
        update({ response: await api.ask(body) });
        setQuestion("");
      } catch (problem) {
        update({ error: describe(problem) });
      } finally {
        setBusy(false);
      }
    }

    return html`
      <div className="ask">
        <form className="card" onSubmit=${submit}>
          <h2>Ask a question</h2>
          <textarea dir="auto" rows="3" value=${question} placeholder="Ask in English, Urdu, Arabic…"
            onChange=${(e) => setQuestion(e.target.value)}
            onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) submit(e); }}></textarea>
          <div className="row">
            <span className=${`small ${question.length > MAX_QUESTION ? "over" : "muted"}`}>
              ${question.length}/${MAX_QUESTION}
            </span>
            <span className="muted small">
              ${selected.length ? `Searching ${selected.length} selected` : "Searching all documents"}
            </span>
            <label className="inline small">Chunks
              <select value=${topK} onChange=${(e) => setTopK(Number(e.target.value))}>
                ${[3, 5, 8, 10].map((k) => html`<option key=${k} value=${k}>${k}</option>`)}
              </select>
            </label>
            <button className="primary" disabled=${busy}>${busy ? "Thinking…" : "Ask"}</button>
          </div>
        </form>
        ${history.map((item) => html`<${Exchange} key=${item.id} item=${item} />`)}
      </div>`;
  }

  function Monitoring() {
    const [data, setData] = useState(null);
    const [error, setError] = useState("");

    const load = useCallback(async () => {
      try {
        setData(await api.metrics());
        setError("");
      } catch (problem) {
        setError(describe(problem));
      }
    }, []);

    useEffect(() => { load(); }, [load]);

    if (error) return html`<main className="monitor"><${Alert}>${error}<//></main>`;
    if (!data) return html`<main className="monitor"><p className="muted pulse">Loading metrics…</p></main>`;

    const money = (value) => `$${value.toFixed(6)}`;
    const tiles = [
      ["Questions", data.requests],
      ["Answered", data.answered],
      ["Blocked", data.blocked],
      ["Error rate", `${(data.error_rate * 100).toFixed(1)}%`],
      ["Latency p50", `${data.latency_p50_ms} ms`],
      ["Latency p95", `${data.latency_p95_ms} ms`],
      ["Tokens in / out", `${data.input_tokens} / ${data.output_tokens}`],
      ["Cost per question", money(data.cost_per_question_usd)],
      ["Total cost", money(data.total_cost_usd)],
    ];
    const slowest = Math.max(1, ...Object.values(data.step_p50_ms));

    return html`
      <main className="monitor">
        <div className="row">
          <h2>Your questions</h2>
          <button className="primary" onClick=${load}>Refresh</button>
        </div>
        <div className="tiles">
          ${tiles.map(([label, value]) => html`
            <div className="card" key=${label}><span className="muted small">${label}</span><strong>${value}</strong></div>`)}
        </div>
        <p className="muted small">Costs are estimates at paid-tier list prices; the free tier is not billed.</p>
        <section className="card">
          <h2>Median time per step</h2>
          ${Object.entries(data.step_p50_ms).map(([step, ms]) => html`
            <div key=${step}>
              <span className="small">${step}: ${ms} ms</span>
              <div className="bar"><div style=${{ width: `${(ms / slowest) * 100}%` }}></div></div>
            </div>`)}
        </section>
        <section className="card scroll">
          <h2>Recent traces</h2>
          <table>
            <thead><tr>${["Time", "Request", "Status", "Model", "Total ms", "Steps (ms)", "Tokens", "Cost"]
              .map((h) => html`<th key=${h}>${h}</th>`)}</tr></thead>
            <tbody>
              ${data.recent.map((t) => html`
                <tr key=${t.request_id}>
                  <td>${new Date(t.created_at).toLocaleTimeString()}</td>
                  <td><code>${t.request_id}</code></td>
                  <td>${t.http_status} ${t.status}</td>
                  <td>${t.model ?? "-"}</td>
                  <td>${t.latency_ms}</td>
                  <td>${Object.entries(t.timings_ms).map(([k, v]) => `${k} ${v}`).join(", ") || "-"}</td>
                  <td>${t.input_tokens}/${t.output_tokens}</td>
                  <td>${money(t.cost_usd)}</td>
                </tr>`)}
            </tbody>
          </table>
        </section>
      </main>`;
  }

  function Workspace({ user, onSignOut }) {
    const [view, setView] = useState("ask");
    const [documents, setDocuments] = useState([]);
    const [selected, setSelected] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");

    const refresh = useCallback(async () => {
      try {
        const { documents: list } = await api.listDocuments();
        setDocuments(list);
        setSelected((ids) => ids.filter((id) => list.some((d) => d.document_id === id)));
        setError("");
      } catch (problem) {
        setError(describe(problem));
      } finally {
        setLoading(false);
      }
    }, []);

    useEffect(() => { refresh(); }, [refresh]);

    async function remove(doc) {
      if (!window.confirm(`Delete ${doc.file_name}? Its content will no longer appear in answers.`)) return;
      try {
        await api.deleteDocument(doc.document_id);
      } catch (problem) {
        setError(describe(problem));
      }
      refresh();
    }

    const toggle = (id) =>
      setSelected((ids) => (ids.includes(id) ? ids.filter((i) => i !== id) : [...ids, id]));

    return html`
      <header className="topbar">
        <strong>Grounded RAG</strong>
        <nav>
          <button onClick=${() => setView(view === "ask" ? "monitor" : "ask")}>
            ${view === "ask" ? "Monitoring" : "Back to questions"}
          </button>
          <a href="/docs" target="_blank" rel="noopener">API docs</a>
          <span>${user}</span>
          <button onClick=${onSignOut}>Log out</button>
        </nav>
      </header>
      ${view === "monitor" && html`<${Monitoring} />`}
      <main className="workspace" hidden=${view !== "ask"}>
        <aside>
          <${Uploader} onUploaded=${refresh} />
          ${error && html`<${Alert}>${error}<//>`}
          <${DocumentList} documents=${documents} selected=${selected} loading=${loading}
            onToggle=${toggle} onDelete=${remove} />
        </aside>
        <${AskPanel} selected=${selected} />
      </main>`;
  }

  function App() {
    const [user, setUser] = useState(api.session.token ? api.session.user : null);
    const [notice, setNotice] = useState("");

    useEffect(() => {
      const expired = () => { setUser(null); setNotice("Your session expired. Please log in again."); };
      window.addEventListener("session-expired", expired);
      return () => window.removeEventListener("session-expired", expired);
    }, []);

    return user
      ? html`<${Workspace} user=${user} onSignOut=${() => { api.session.clear(); setUser(null); setNotice(""); }} />`
      : html`<${AuthScreen} notice=${notice} onSignedIn=${setUser} />`;
  }

  ReactDOM.createRoot(document.getElementById("root")).render(html`<${App} />`);
})();
