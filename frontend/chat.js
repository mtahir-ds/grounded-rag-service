/* Centre column: the conversation and the question composer. */
(() => {
  "use strict";

  const { useState, useEffect, useRef } = React;
  const { html, Icon, Alert, RichText } = window.ui;

  const MAX_QUESTION = 1000;
  const SUGGESTIONS = [
    "What are the main topics covered in my documents?",
    "Which limits, deadlines or numbers are mentioned?",
    "Do any of my documents contradict each other?",
  ];
  const STATUS = {
    answered: ["Answered", "success"],
    not_found: ["Not in your documents", "warning"],
    off_topic: ["Off topic", "warning"],
    refused: ["Refused", "error"],
    no_documents: ["No documents", "warning"],
    blocked_output: ["Blocked by output guardrail", "error"],
  };

  function Answer({ item, selected, onShow }) {
    const { response } = item;
    let [label, tone] = STATUS[response.status] ?? [response.status, "warning"];
    const webSources = response.web_sources ?? [];
    if (response.answer_source === "web") [label, tone] = ["Answered from the web", "web"];
    else if (response.answer_source === "documents_and_web") [label, tone] = ["Documents and web", "web"];
    else if (response.status === "not_found" && response.web_searched) label = "Not in your documents or on the web";
    return html`
      <div className="answer-body">
        <span className=${`badge ${tone}`}>${label}</span>
        ${response.web_searched && html`<span className="badge">Searched the web</span>`}
        <div className="prose"><${RichText} text=${response.answer} onCite=${(marker) => onShow(item.id, marker)} /></div>
        ${response.warnings.map((w) => html`<${Alert} key=${w} kind="warning">${w}<//>`)}
        <button type="button" className=${`sources-btn ${selected ? "active" : ""}`} onClick=${() => onShow(item.id)}>
          <${Icon} name="quote" size=${15} />
          ${response.citations.length} citation(s) · ${response.chunk_count} retrieved chunk(s)${webSources.length ? ` · ${webSources.length} web result(s)` : ""}
        </button>
        <div className="meta">
          ${response.model && html`<span>${response.model}</span>`}
          <span>${response.usage.input_tokens} tokens in · ${response.usage.output_tokens} out</span>
          ${Object.keys(response.timings_ms).length > 0 && html`
            <span title="Time per pipeline step">
              ${Object.entries(response.timings_ms).map(([step, ms]) => `${step} ${ms} ms`).join(" · ")}
            </span>`}
        </div>
      </div>`;
  }

  function Exchange({ item, selected, onShow }) {
    return html`
      <article className="exchange">
        <div className="question" dir="auto">${item.question}</div>
        <div className="reply">
          <span className="mark"><${Icon} name="logo" size=${16} /></span>
          ${item.response ? html`<${Answer} item=${item} selected=${selected} onShow=${onShow} />`
            : item.error ? html`<div className="answer-body"><${Alert}>${item.error}<//></div>`
            : html`<div className="answer-body"><div className="typing" aria-label="Checking your documents">
                <i></i><i></i><i></i><span>Checking your documents…</span></div></div>`}
        </div>
      </article>`;
  }

  function Chat({ items, busy, selectedId, onShow, onAsk, documentCount, scopeCount }) {
    const [question, setQuestion] = useState("");
    const [topK, setTopK] = useState(5);
    const thread = useRef(null);
    const box = useRef(null);

    // Bring the newest question to the top so its answer reads from the start.
    const latest = items[items.length - 1];
    useEffect(() => {
      thread.current?.querySelector(".exchange:last-of-type")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, [latest?.id, latest?.response, latest?.error]);

    // Grow the input with its content.
    useEffect(() => {
      box.current.style.height = "auto";
      box.current.style.height = `${Math.min(box.current.scrollHeight, 180)}px`;
    }, [question]);

    async function send(text) {
      if (busy) return;
      if (await onAsk(text, topK)) setQuestion(""); // keep the text if the request failed
    }

    function submit(event) {
      event.preventDefault();
      send(question.trim());
    }

    return html`
      <section className="chat">
        <div className="thread" ref=${thread}>
          <div className="column">
            ${items.length === 0 && html`
              <div className="welcome">
                <span className="mark large"><${Icon} name="logo" size=${28} /></span>
                <h2>Ask your documents</h2>
                <p>${documentCount
                  ? "Answers come from your files with citations you can check. If they are not enough, the assistant may search the web and label those answers."
                  : "Upload a document from the sidebar, then ask a question about it."}</p>
                <div className="suggestions">
                  ${SUGGESTIONS.map((s) => html`<button type="button" key=${s} onClick=${() => send(s)}>${s}</button>`)}
                </div>
              </div>`}
            ${items.map((item) => html`
              <${Exchange} key=${item.id} item=${item} selected=${selectedId === item.id} onShow=${onShow} />`)}
          </div>
        </div>
        <form className="composer column" onSubmit=${submit}>
          <div className="composer-box">
            <textarea ref=${box} dir="auto" rows="1" value=${question} aria-label="Question"
              placeholder="Ask a question in English, Urdu or Arabic…"
              onChange=${(e) => setQuestion(e.target.value)}
              onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) submit(e); }}></textarea>
            <div className="composer-bar">
              <span className="pill">${scopeCount ? `${scopeCount} selected document(s)` : "All documents"}</span>
              <label className="pill">Top chunks
                <select value=${topK} onChange=${(e) => setTopK(Number(e.target.value))}>
                  ${[3, 5, 8, 10].map((k) => html`<option key=${k} value=${k}>${k}</option>`)}
                </select>
              </label>
              <span className=${`counter ${question.length > MAX_QUESTION ? "over" : ""}`}>${question.length}/${MAX_QUESTION}</span>
              <button className="send" aria-label="Ask" title="Ask (Enter)" disabled=${busy}>
                ${busy ? html`<span className="spinner"></span>` : html`<${Icon} name="send" />`}
              </button>
            </div>
          </div>
          <small className="hint">Each question is answered on its own. Check the cited sources.</small>
        </form>
      </section>`;
  }

  window.views = { ...window.views, Chat };
})();
