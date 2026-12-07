/* Right-hand panel: citations and the chunks retrieved for the selected answer. */
(() => {
  "use strict";

  const { useState, useEffect, useRef } = React;
  const { html, Icon, location } = window.ui;

  function Chunk({ chunk, active, register }) {
    const [expanded, setExpanded] = useState(false);
    const long = chunk.text.length > 220;
    return html`
      <li ref=${register} className=${`chunk ${active ? "active" : ""} ${chunk.cited ? "cited" : ""}`}>
        <header>
          <span className="marker">${chunk.marker}</span>
          <div className="chunk-title">
            <strong title=${chunk.file_name}>${chunk.file_name}</strong>
            <small>${location(chunk)} · chunk ${chunk.position + 1}</small>
          </div>
          ${chunk.cited && html`<span className="badge success">Cited</span>`}
        </header>
        <div className="score" title="Cosine similarity">
          <div className="meter"><div style=${{ width: `${Math.max(0, Math.min(1, chunk.score)) * 100}%` }}></div></div>
          <span>score ${chunk.score.toFixed(4)}</span>
        </div>
        <p dir="auto" className=${expanded || !long ? "" : "clamp"}>${chunk.text}</p>
        ${long && html`
          <button type="button" className="link" onClick=${() => setExpanded(!expanded)}>
            ${expanded ? "Show less" : "Show full chunk"}
          </button>`}
      </li>`;
  }

  function hostOf(url) {
    try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
  }

  /* A web search result. Shown apart from document chunks and always labelled as web content. */
  function WebResult({ source, active, register }) {
    const [expanded, setExpanded] = useState(false);
    const safe = /^https?:\/\//i.test(source.url);
    const long = source.snippet.length > 220;
    return html`
      <li ref=${register} className=${`chunk web ${active ? "active" : ""} ${source.cited ? "cited" : ""}`}>
        <header>
          <span className="marker web">W${source.marker}</span>
          <div className="chunk-title">
            <strong title=${source.title}>${source.title}</strong>
            <small>${hostOf(source.url)}</small>
          </div>
          ${source.cited && html`<span className="badge web">Cited</span>`}
        </header>
        <p dir="auto" className=${expanded || !long ? "" : "clamp"}>${source.snippet}</p>
        <div className="web-actions">
          ${long && html`
            <button type="button" className="link" onClick=${() => setExpanded(!expanded)}>
              ${expanded ? "Show less" : "Show full excerpt"}
            </button>`}
          ${safe && html`<a className="link" href=${source.url} target="_blank" rel="noopener noreferrer nofollow">Open page</a>`}
        </div>
      </li>`;
  }

  function EvidencePanel({ item, focus, onFocus, onClose, open }) {
    const nodes = useRef({});
    const response = item?.response;
    const webSources = response?.web_sources ?? [];

    useEffect(() => {
      if (focus?.marker) nodes.current[focus.marker]?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }, [focus?.nonce, item?.id]);

    return html`
      <aside className=${`panel-right ${open ? "open" : ""}`} aria-label="Citations and retrieved chunks">
        <header className="panel-head">
          <div>
            <h3>Retrieved chunks: ${response ? response.chunk_count : 0}</h3>
            <small>${response
              ? `${response.citations.length} cited · ranked by similarity${response.web_searched ? ` · ${webSources.length} web result(s)` : ""}`
              : "Citations appear here"}</small>
          </div>
          <button type="button" className="icon-btn" aria-label="Close sources panel" onClick=${onClose}>
            <${Icon} name="close" size=${16} />
          </button>
        </header>
        <div className="panel-body">
          ${!response && html`
            <div className="panel-empty">
              <span className="mark soft"><${Icon} name="quote" /></span>
              <p>Ask a question to see the exact passages used, with their similarity scores.</p>
            </div>`}
          ${response && html`
            <p className="panel-question" dir="auto">${item.question}</p>
            ${response.citations.length > 0 && html`
              <h4>Citations</h4>
              <div className="citation-list">
                ${response.citations.map((c) => html`
                  <button type="button" key=${c.chunk_id} onClick=${() => onFocus(item.id, c.marker)}>
                    <span className="marker">${c.marker}</span>
                    <span><b>${c.file_name}</b><small>${location(c)}</small></span>
                  </button>`)}
              </div>`}
            <h4>All retrieved chunks <small className="muted">(your documents)</small></h4>
            ${response.chunk_count === 0 && html`<p className="muted small">No chunk passed the similarity threshold.</p>`}
            <ol className="chunks">
              ${response.retrieved_chunks.map((c) => html`
                <${Chunk} key=${`${item.id}-${c.chunk_id}`} chunk=${c} active=${focus?.marker === c.marker}
                  register=${(node) => { nodes.current[c.marker] = node; }} />`)}
            </ol>
            ${response.web_searched && html`
              <h4 className="web-heading"><${Icon} name="globe" size=${14} /> Web results <small className="muted">(web search, not your documents)</small></h4>
              ${webSources.length === 0 && html`<p className="muted small">The web search returned no usable results.</p>`}
              <ol className="chunks">
                ${webSources.map((w) => html`
                  <${WebResult} key=${`${item.id}-w${w.marker}`} source=${w} active=${focus?.marker === `W${w.marker}`}
                    register=${(node) => { nodes.current[`W${w.marker}`] = node; }} />`)}
              </ol>`}`}
        </div>
      </aside>`;
  }

  window.views = { ...window.views, EvidencePanel };
})();
