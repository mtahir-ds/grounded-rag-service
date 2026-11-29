/* Sidebar: upload area, document list and account. */
(() => {
  "use strict";

  const { useState, useRef, useEffect } = React;
  const { html, Icon, Alert, describe, fileSize } = window.ui;
  const { api } = window;

  function Uploader({ onUploaded }) {
    const [results, setResults] = useState([]);
    const [busy, setBusy] = useState(false);
    const [dragging, setDragging] = useState(false);
    const input = useRef(null);

    async function upload(files) {
      if (!files.length || busy) return;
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
      <div>
        <label className=${`dropzone ${dragging ? "dragging" : ""} ${busy ? "busy" : ""}`}
          onDragOver=${(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave=${() => setDragging(false)}
          onDrop=${(e) => { e.preventDefault(); setDragging(false); upload([...e.dataTransfer.files]); }}>
          <span className="mark soft">${busy ? html`<span className="spinner"></span>` : html`<${Icon} name="upload" />`}</span>
          <span>
            <strong>${busy ? "Uploading…" : "Upload documents"}</strong>
            <small>PDF, DOCX, PPTX, TXT, MD · max 4 MB</small>
          </span>
          <input ref=${input} className="sr-only" type="file" multiple disabled=${busy}
            onChange=${(e) => upload([...e.target.files])} />
        </label>
        ${results.length > 0 && html`
          <div className="uploads">
            ${!busy && html`<button type="button" className="link" onClick=${() => setResults([])}>Clear messages</button>`}
            ${results.map((r, i) => html`<${Alert} key=${i} kind=${r.kind}><b>${r.name}</b> ${r.text}<//>`)}
          </div>`}
      </div>`;
  }

  function ConfirmDelete({ document: doc, onCancel, onConfirm }) {
    const cancel = useRef(null);
    useEffect(() => {
      cancel.current.focus();
      const escape = (e) => e.key === "Escape" && onCancel();
      window.addEventListener("keydown", escape);
      return () => window.removeEventListener("keydown", escape);
    }, [onCancel]);

    return html`
      <div className="overlay" onClick=${onCancel}>
        <div className="modal" role="dialog" aria-modal="true" aria-labelledby="confirm-title"
          onClick=${(e) => e.stopPropagation()}>
          <h3 id="confirm-title">Delete this document?</h3>
          <p><b>${doc.file_name}</b> and its content will no longer appear in answers.</p>
          <div className="actions">
            <button ref=${cancel} type="button" className="btn" onClick=${onCancel}>Cancel</button>
            <button type="button" className="btn danger" onClick=${onConfirm}>Delete document</button>
          </div>
        </div>
      </div>`;
  }

  function Sidebar({
    user, documents, loading, error, selected, onToggle, onClear, onDelete, onUploaded, onSignOut, open, onClose,
    chats, activeChat, view, onNewChat, onOpenChat, onRemoveChat, onMonitoring, theme, onToggleTheme,
  }) {
    const [pending, setPending] = useState(null);
    const cancel = React.useCallback(() => setPending(null), []);

    return html`
      <aside className=${`sidebar ${open ? "open" : ""}`}>
        <div className="brand">
          <span className="mark"><${Icon} name="logo" size=${20} /></span>Grounded RAG
          <button type="button" className="icon-btn only-mobile" aria-label="Close menu" onClick=${onClose}>
            <${Icon} name="close" />
          </button>
        </div>
        <button type="button" className="btn primary block" onClick=${onNewChat}>
          <${Icon} name="plus" size=${16} />New chat
        </button>
        <${Uploader} onUploaded=${onUploaded} />
        <div className="section-title">
          <span>Your documents <span className="count">${documents.length}</span></span>
          ${selected.length > 0 && html`<button type="button" className="link" onClick=${onClear}>Search all</button>`}
        </div>
        ${error && html`<${Alert}>${error}<//>`}
        <div className="doc-scroll">
          ${loading && html`<div className="skeleton"></div><div className="skeleton"></div>`}
          ${!loading && !documents.length && html`
            <p className="empty-docs">No documents yet. Upload one to start asking questions.</p>`}
          <ul className="documents">
            ${documents.map((doc) => html`
              <li key=${doc.document_id} className=${selected.includes(doc.document_id) ? "selected" : ""}>
                <span className=${`filetype ${doc.file_type}`}>${doc.file_type}</span>
                <label>
                  <span className="name" title=${doc.file_name}>${doc.file_name}</span>
                  <small>${fileSize(doc.size_bytes)} · ${doc.chunk_count} chunks${doc.page_count ? ` · ${doc.page_count} pages` : ""}</small>
                  ${doc.flagged_chunks > 0 && html`<span className="badge warning">Flagged content</span>`}
                </label>
                <input type="checkbox" title="Search only selected documents"
                  aria-label=${`Search only ${doc.file_name}`}
                  checked=${selected.includes(doc.document_id)} onChange=${() => onToggle(doc.document_id)} />
                <button type="button" className="icon-btn delete" aria-label=${`Delete ${doc.file_name}`}
                  title="Delete" onClick=${() => setPending(doc)}><${Icon} name="trash" size=${16} /></button>
              </li>`)}
          </ul>
        </div>
        ${chats.length > 0 && html`
          <div className="section-title"><span>Recent chats</span></div>
          <ul className="chats">
            ${chats.map((chat) => html`
              <li key=${chat.id} className=${view === "chat" && chat.id === activeChat ? "active" : ""}>
                <button type="button" className="chat-link" title=${chat.title} dir="auto"
                  onClick=${() => onOpenChat(chat.id)}>${chat.title}</button>
                <button type="button" className="icon-btn" aria-label=${`Remove chat ${chat.title}`}
                  title="Remove chat" onClick=${() => onRemoveChat(chat.id)}><${Icon} name="close" size=${14} /></button>
              </li>`)}
          </ul>`}
        <nav className="side-nav">
          <button type="button" className=${view === "monitoring" ? "active" : ""} onClick=${onMonitoring}>
            <${Icon} name="chart" size=${16} />Monitoring
          </button>
          <a href="/docs" target="_blank" rel="noopener"><${Icon} name="code" size=${16} />API docs</a>
          <button type="button" onClick=${onToggleTheme}>
            <${Icon} name=${theme === "dark" ? "sun" : "moon"} size=${16} />${theme === "dark" ? "Light theme" : "Dark theme"}
          </button>
        </nav>
        <div className="account">
          <span className="avatar">${(user || "?").slice(0, 1).toUpperCase()}</span>
          <span className="name">${user}</span>
          <button type="button" className="icon-btn" aria-label="Log out" title="Log out" onClick=${onSignOut}>
            <${Icon} name="logout" />
          </button>
        </div>
        ${pending && ReactDOM.createPortal(html`
          <${ConfirmDelete} document=${pending} onCancel=${cancel}
            onConfirm=${() => { onDelete(pending); setPending(null); }} />`, window.document.body)}
      </aside>`;
  }

  window.views = { ...window.views, Sidebar };
})();
