/* Application shell: sidebar, conversation and evidence panel (React, no build step). */
(() => {
  "use strict";

  const { useState, useEffect, useCallback } = React;
  const { html, Icon, describe } = window.ui;
  const { api, chatHistory } = window;
  const { AuthScreen, Sidebar, Chat, EvidencePanel, Monitoring } = window.views;

  const THEME_KEY = "rag-theme";
  const WIDE_SCREEN = "(min-width: 1181px)";
  const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

  /* Follow the system theme until the user picks one. */
  function useTheme() {
    const system = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    const [theme, setTheme] = useState(() => localStorage.getItem(THEME_KEY) || system);
    useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
    const toggle = () => setTheme((current) => {
      const next = current === "dark" ? "light" : "dark";
      localStorage.setItem(THEME_KEY, next);
      return next;
    });
    return [theme, toggle];
  }

  /* Conversations and the questions asked in them. */
  function useChats(user, scope) {
    const [chats, setChats] = useState(() => chatHistory.load(user));
    const [activeId, setActiveId] = useState(() => chats[0]?.id ?? null);
    const [busy, setBusy] = useState(false);

    useEffect(() => { chatHistory.save(user, chats); }, [user, chats]);

    async function ask(question, topK) {
      const chatId = activeId ?? newId();
      const itemId = newId();
      const item = { id: itemId, question: question || "(empty question)" };
      setChats((all) => {
        const current = all.find((c) => c.id === chatId) ?? { id: chatId, title: item.question.slice(0, 60), items: [] };
        return [{ ...current, items: [...current.items, item] }, ...all.filter((c) => c.id !== chatId)];
      });
      setActiveId(chatId);
      setBusy(true);
      const update = (patch) => setChats((all) => all.map((c) => (c.id !== chatId ? c : {
        ...c, items: c.items.map((i) => (i.id === itemId ? { ...i, ...patch } : i)),
      })));
      try {
        const body = { question, top_k: topK };
        if (scope.length) body.document_ids = scope;
        update({ response: await api.ask(body) });
        return true;
      } catch (problem) {
        update({ error: describe(problem) });
        return false;
      } finally {
        setBusy(false);
      }
    }

    function remove(id) {
      setChats((all) => all.filter((c) => c.id !== id));
      if (id === activeId) setActiveId(null);
    }

    const purge = useCallback((ids) => setChats((all) => chatHistory.purge(all, ids)), []);
    const items = chats.find((c) => c.id === activeId)?.items ?? [];
    return { chats, activeId, setActiveId, items, busy, ask, remove, purge };
  }

  function Workspace({ user, onSignOut, theme, onToggleTheme }) {
    const [view, setView] = useState("chat");
    const [menu, setMenu] = useState(false);
    const [panel, setPanel] = useState(() => window.matchMedia(WIDE_SCREEN).matches);
    const [focus, setFocus] = useState(null); // the answer and chunk shown on the right
    const [documents, setDocuments] = useState([]);
    const [selected, setSelected] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");
    const conversation = useChats(user, selected);
    const { items } = conversation;

    const refresh = useCallback(async () => {
      try {
        const { documents: list } = await api.listDocuments();
        const ids = new Set(list.map((d) => d.document_id));
        setDocuments(list);
        setSelected((current) => current.filter((id) => ids.has(id)));
        conversation.purge(ids);
        setError("");
      } catch (problem) {
        setError(describe(problem));
      } finally {
        setLoading(false);
      }
    }, [conversation.purge]);

    useEffect(() => { refresh(); }, [refresh]);

    async function removeDocument(doc) {
      try {
        await api.deleteDocument(doc.document_id);
        await refresh();
      } catch (problem) {
        setError(describe(problem));
      }
    }

    const toggle = (id) =>
      setSelected((ids) => (ids.includes(id) ? ids.filter((i) => i !== id) : [...ids, id]));

    // The panel follows the newest question unless an earlier answer was picked.
    const shown = items.find((i) => i.id === focus?.itemId) ?? items[items.length - 1];

    function show(itemId, marker) {
      setFocus({ itemId, marker, nonce: Date.now() });
      setPanel(true);
    }

    function openChat(id) {
      conversation.setActiveId(id);
      setFocus(null);
      setView("chat");
      setMenu(false);
    }

    function ask(question, topK) {
      setFocus(null);
      return conversation.ask(question, topK);
    }

    const title = view === "monitoring" ? "Monitoring"
      : conversation.chats.find((c) => c.id === conversation.activeId)?.title ?? "New chat";

    return html`
      <div className=${`app ${view === "chat" && panel ? "with-panel" : ""}`}>
        <${Sidebar} user=${user} documents=${documents} loading=${loading} error=${error}
          selected=${selected} onToggle=${toggle} onClear=${() => setSelected([])} onDelete=${removeDocument}
          onUploaded=${refresh} onSignOut=${onSignOut} open=${menu} onClose=${() => setMenu(false)}
          chats=${conversation.chats} activeChat=${conversation.activeId} view=${view}
          onNewChat=${() => openChat(null)} onOpenChat=${openChat} onRemoveChat=${conversation.remove}
          onMonitoring=${() => { setView("monitoring"); setMenu(false); }}
          theme=${theme} onToggleTheme=${onToggleTheme} />
        ${menu && html`<div className="scrim" onClick=${() => setMenu(false)}></div>`}
        <main className="main">
          <header className="topbar">
            <button type="button" className="icon-btn only-mobile" aria-label="Open menu" onClick=${() => setMenu(true)}>
              <${Icon} name="menu" />
            </button>
            <h1 dir="auto">${title}</h1>
            ${view === "chat" && html`
              <button type="button" className="btn ghost" aria-expanded=${panel} onClick=${() => setPanel(!panel)}>
                <${Icon} name="panel" size=${16} />Sources
              </button>`}
            ${view === "monitoring" && html`
              <button type="button" className="btn ghost" onClick=${() => setView("chat")}>Back to chat</button>`}
          </header>
          <div className="view" hidden=${view !== "chat"}>
            <${Chat} key=${user} items=${items} busy=${conversation.busy} selectedId=${panel ? shown?.id : null}
              onShow=${show} onAsk=${ask} documentCount=${documents.length} scopeCount=${selected.length} />
          </div>
          ${view === "monitoring" && html`<div className="view scrolls"><${Monitoring} /></div>`}
        </main>
        ${view === "chat" && html`
          <${EvidencePanel} item=${shown} focus=${focus} onFocus=${show} open=${panel} onClose=${() => setPanel(false)} />`}
      </div>`;
  }

  function App() {
    const [user, setUser] = useState(api.session.token ? api.session.user : null);
    const [notice, setNotice] = useState("");
    const [theme, toggleTheme] = useTheme();

    useEffect(() => {
      const expired = () => { setUser(null); setNotice("Your session expired. Please log in again."); };
      window.addEventListener("session-expired", expired);
      return () => window.removeEventListener("session-expired", expired);
    }, []);

    const signOut = () => { api.session.clear(); setUser(null); setNotice(""); };

    return user
      ? html`<${Workspace} key=${user} user=${user} onSignOut=${signOut} theme=${theme} onToggleTheme=${toggleTheme} />`
      : html`<${AuthScreen} notice=${notice} onSignedIn=${setUser} />`;
  }

  ReactDOM.createRoot(document.getElementById("root")).render(html`<${App} />`);
})();
