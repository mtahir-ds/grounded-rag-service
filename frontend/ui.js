/* Shared building blocks: icons, formatting helpers and the answer renderer. */
(() => {
  "use strict";

  const { createElement: h, Fragment } = React;
  const html = htm.bind(h);

  // 24x24 outline icons, drawn inline so no icon library or CDN is needed.
  const ICONS = {
    logo: "M12 3 3 7.5l9 4.5 9-4.5L12 3Z M3 12l9 4.5 9-4.5 M3 16.5 12 21l9-4.5",
    upload: "M12 16V4 M7 9l5-5 5 5 M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3",
    file: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5Z M14 3v5h5",
    trash: "M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 11v5 M14 11v5",
    send: "M5 12h14 M13 6l6 6-6 6",
    chat: "M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5Z",
    chart: "M4 20V10 M10 20V4 M16 20v-7 M22 20H2",
    code: "M8 8l-4 4 4 4 M16 8l4 4-4 4 M14 5l-4 14",
    logout: "M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3 M10 8l-4 4 4 4 M6 12h10",
    sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l1.5 1.5 M17.5 17.5 19 19 M19 5l-1.5 1.5 M6.5 17.5 5 19",
    moon: "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5Z",
    menu: "M4 6h16 M4 12h16 M4 18h16",
    close: "M6 6l12 12 M18 6 6 18",
    plus: "M12 5v14 M5 12h14",
    panel: "M4 4h16v16H4V4Z M15 4v16",
    chevron: "M9 6l6 6-6 6",
    check: "M5 13l4 4L19 7",
    alert: "M12 9v4 M12 17h.01 M10.3 4 2.5 18a2 2 0 0 0 1.7 3h15.600a2 2 0 0 0 1.700-3L13.700 4a2 2 0 0 0-3.400 0Z",
    shield: "M12 3 5 6v5c0 4.5 3 8.5 7 10 4-1.5 7-5.500 7-10V6l-7-3Z M9 12l2 2 4-4",
    quote: "M8 7H4v6h4c0 2-1 3-3 4 M18 7h-4v6h4c0 2-1 3-3 4",
    globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z M3 12h18 M12 3c3 3 3 15 0 18 M12 3c-3 3-3 15 0 18",
    clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z M12 7v5l3 2",
    coin: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z M15 9c-.5-1-1.500-1.500-3-1.500-1.700 0-3 .900-3 2.200 0 3 6 1.600 6 4.600 0 1.300-1.300 2.200-3 2.200-1.500 0-2.600-.600-3-1.600 M12 6v1.500 M12 16.500V18",
  };

  function Icon({ name, size = 18 }) {
    return html`
      <svg className="icon" width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d=${ICONS[name]} />
      </svg>`;
  }

  function Alert({ kind = "error", children }) {
    const icon = kind === "success" ? "check" : "alert";
    return html`
      <div className=${`alert ${kind}`} role="alert">
        <${Icon} name=${icon} size=${16} /><div>${children}</div>
      </div>`;
  }

  const describe = (error) =>
    error.status ? `${error.status} ${error.code}: ${error.message}` : error.message;
  const location = (source) =>
    [source.page && `Page ${source.page}`, source.section].filter(Boolean).join(" · ") || "Document";
  const fileSize = (bytes) =>
    bytes < 1048576 ? `${Math.ceil(bytes / 1024)} KB` : `${(bytes / 1048576).toFixed(1)} MB`;

  /* Inline formatting: **bold**, `code`, [n] document citations and [W1] web citations.
     Output is React text, never raw HTML. */
  function inline(text, onCite) {
    return text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[W?\d+\])/).map((part, index) => {
      const cite = part.match(/^\[(W?)(\d+)\]$/);
      if (cite) {
        const web = cite[1] === "W";
        const marker = web ? `W${cite[2]}` : Number(cite[2]);
        return html`<button key=${index} type="button" className=${`cite ${web ? "web" : ""}`}
          title=${web ? `Show web result ${cite[2]}` : `Show source ${cite[2]}`}
          onClick=${() => onCite(marker)}>${web ? `W${cite[2]}` : cite[2]}</button>`;
      }
      if (part.startsWith("**") && part.endsWith("**")) return h("strong", { key: index }, part.slice(2, -2));
      if (part.startsWith("`") && part.endsWith("`")) return h("code", { key: index }, part.slice(1, -1));
      return part;
    });
  }

  /* Minimal Markdown blocks: paragraphs, headings, bulleted and numbered lists. */
  function RichText({ text, onCite }) {
    const blocks = [];
    for (const raw of text.split("\n")) {
      const line = raw.trim();
      if (!line) continue;
      const bullet = line.match(/^[-*•]\s+(.*)/);
      const number = line.match(/^\d+[.)]\s+(.*)/);
      const heading = line.match(/^#{1,4}\s+(.*)/);
      const type = bullet ? "ul" : number ? "ol" : heading ? "h4" : "p";
      const content = (bullet || number || heading)?.[1] ?? line;
      const last = blocks[blocks.length - 1];
      if ((type === "ul" || type === "ol") && last?.type === type) last.items.push(content);
      else blocks.push({ type, items: [content] });
    }
    return h(Fragment, null, blocks.map(({ type, items }, index) =>
      type === "ul" || type === "ol"
        ? h(type, { key: index, dir: "auto" },
            items.map((item, i) => h("li", { key: i, dir: "auto" }, inline(item, onCite))))
        : h(type, { key: index, dir: "auto" }, inline(items[0], onCite))));
  }

  window.ui = { html, Icon, Alert, RichText, describe, location, fileSize };
})();
