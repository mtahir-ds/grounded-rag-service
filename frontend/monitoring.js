/* Monitoring dashboard: latency, tokens, cost, errors and traces. */
(() => {
  "use strict";

  const { useState, useEffect, useCallback } = React;
  const { html, Icon, Alert, describe } = window.ui;
  const { api } = window;

  const money = (value) => `$${value.toFixed(6)}`;
  const number = (value) => value.toLocaleString();
  const STEPS = ["guardrail", "retrieval", "llm"];

  function Stat({ icon, label, value, note }) {
    return html`
      <div className="stat">
        <div className="stat-label"><span>${label}</span><${Icon} name=${icon} size=${16} /></div>
        <strong>${value}</strong>
        <small>${note}</small>
      </div>`;
  }

  const tone = (trace) => (trace.http_status >= 429 ? "error" : trace.status === "answered" ? "success" : "warning");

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

    if (error) return html`<section className="dashboard"><${Alert}>${error}<//></section>`;
    if (!data) return html`<section className="dashboard"><div className="skeleton tall"></div></section>`;

    const slowest = Math.max(1, ...Object.values(data.step_p50_ms));
    const steps = STEPS.filter((step) => step in data.step_p50_ms);

    return html`
      <section className="dashboard">
        <div className="page-head">
          <div><h2>Monitoring</h2><p className="muted">Figures for your own questions.</p></div>
          <button type="button" className="btn" onClick=${load}>Refresh</button>
        </div>
        <div className="stats">
          <${Stat} icon="chat" label="Questions" value=${number(data.requests)}
            note=${`${data.answered} answered · ${data.blocked} blocked`} />
          <${Stat} icon="clock" label="Latency p50" value=${`${number(data.latency_p50_ms)} ms`}
            note=${`p95 ${number(data.latency_p95_ms)} ms`} />
          <${Stat} icon="alert" label="Error rate" value=${`${(data.error_rate * 100).toFixed(1)}%`}
            note=${`${data.errors} failed request(s)`} />
          <${Stat} icon="code" label="Tokens" value=${number(data.input_tokens + data.output_tokens)}
            note=${`${number(data.input_tokens)} in · ${number(data.output_tokens)} out`} />
          <${Stat} icon="coin" label="Total cost" value=${money(data.total_cost_usd)}
            note=${`Estimate for ${data.requests} question(s)`} />
          <${Stat} icon="coin" label="Cost per question" value=${money(data.cost_per_question_usd)}
            note="Average per answer model call" />
        </div>
        <div className="panel">
          <h3>Median time per step</h3>
          ${!steps.length && html`<p className="muted">Ask a question to see timings.</p>`}
          ${steps.map((step) => html`
            <div className="step" key=${step}>
              <span>${step === "llm" ? "LLM" : step}</span>
              <div className="meter"><div className=${step} style=${{ width: `${(data.step_p50_ms[step] / slowest) * 100}%` }}></div></div>
              <b>${data.step_p50_ms[step]} ms</b>
            </div>`)}
          <p className="muted small">Guardrail and retrieval run in parallel.</p>
        </div>
        <div className="panel">
          <h3>Recent traces</h3>
          <div className="table-scroll">
            <table>
              <thead><tr>${["Time", "Request ID", "Status", "Model", "Total", "Steps (ms)", "Tokens", "Cost"]
                .map((title) => html`<th key=${title}>${title}</th>`)}</tr></thead>
              <tbody>
                ${data.recent.map((t) => html`
                  <tr key=${t.request_id}>
                    <td>${new Date(t.created_at).toLocaleTimeString()}</td>
                    <td><code>${t.request_id}</code></td>
                    <td><span className=${`badge ${tone(t)}`}>${t.http_status} ${t.status}</span></td>
                    <td>${t.model ?? "–"}</td>
                    <td>${number(t.latency_ms)} ms</td>
                    <td>${Object.entries(t.timings_ms).map(([k, v]) => `${k} ${v}`).join(" · ") || "–"}</td>
                    <td>${t.input_tokens} / ${t.output_tokens}</td>
                    <td>${money(t.cost_usd)}</td>
                  </tr>`)}
              </tbody>
            </table>
          </div>
        </div>
        <p className="muted small">Costs cover the answer model only, estimated at paid-tier list prices; the free tier is not billed.</p>
      </section>`;
  }

  window.views = { ...window.views, Monitoring };
})();
