/* Login and signup screen. */
(() => {
  "use strict";

  const { useState } = React;
  const { html, Icon, Alert, describe } = window.ui;
  const { api } = window;

  const FEATURES = [
    ["quote", "Cited answers", "Every statement links to the exact passage it came from."],
    ["shield", "Guarded by design", "Refuses what your documents do not cover and blocks injection attempts."],
    ["globe", "Ask in your language", "English, Urdu or Arabic questions over the same documents."],
  ];

  function AuthScreen({ onSignedIn, notice }) {
    const [mode, setMode] = useState("login");
    const [username, setUsername] = useState("");
    const [password, setPassword] = useState("");
    const [visible, setVisible] = useState(false);
    const [error, setError] = useState("");
    const [busy, setBusy] = useState(false);
    const signingUp = mode === "signup";

    async function submit(event) {
      event.preventDefault();
      setBusy(true);
      setError("");
      try {
        const credentials = { username, password };
        if (signingUp) await api.signup(credentials);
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
        <section className="hero">
          <div className="brand"><span className="mark"><${Icon} name="logo" size=${20} /></span>Grounded RAG</div>
          <h1>Answers you can verify, from documents you trust.</h1>
          <ul>
            ${FEATURES.map(([icon, title, text]) => html`
              <li key=${title}>
                <span className="mark soft"><${Icon} name=${icon} /></span>
                <div><strong>${title}</strong><p>${text}</p></div>
              </li>`)}
          </ul>
        </section>
        <section className="auth-panel">
          <form onSubmit=${submit}>
            <h2>${signingUp ? "Create your account" : "Welcome back"}</h2>
            <p className="muted">${signingUp ? "Your documents stay private to you." : "Log in to continue to your workspace."}</p>
            <div className="segmented">
              ${[["login", "Log in"], ["signup", "Sign up"]].map(([name, label]) => html`
                <button type="button" key=${name} className=${mode === name ? "active" : ""}
                  onClick=${() => { setMode(name); setError(""); }}>${label}</button>`)}
            </div>
            <label className="field">Username
              <input value=${username} onChange=${(e) => setUsername(e.target.value)} required
                minLength="3" maxLength="32" pattern="[A-Za-z0-9_.\\-]+" autoComplete="username" />
            </label>
            <div className="field">
              <label htmlFor="password">Password</label>
              <div className="reveal">
                <input id="password" type=${visible ? "text" : "password"} value=${password} required
                  minLength="8" maxLength="72" onChange=${(e) => setPassword(e.target.value)}
                  autoComplete=${signingUp ? "new-password" : "current-password"} />
                <button type="button" onClick=${() => setVisible(!visible)}>${visible ? "Hide" : "Show"}</button>
              </div>
              ${signingUp && html`<small className="muted">At least 8 characters.</small>`}
            </div>
            ${notice && !error && html`<${Alert} kind="info">${notice}<//>`}
            ${error && html`<${Alert}>${error}<//>`}
            <button className="btn primary block" disabled=${busy}>
              ${busy ? "Please wait…" : signingUp ? "Create account" : "Log in"}
            </button>
          </form>
        </section>
      </main>`;
  }

  window.views = { ...window.views, AuthScreen };
})();
