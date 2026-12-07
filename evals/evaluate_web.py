"""Measure the agent's web search routing and the latency a search adds.

    python -m evals.evaluate_web              # 3 runs of the 12 questions in golden_web.json
    python -m evals.evaluate_web --runs 1

The corpus is indexed in an in-memory Qdrant with the production settings (500-token
chunks, dense retrieval, threshold 0.55). The model decides whether to search: nothing in
this script or in the service forces it. Answers are not cached, so latency is real.
"""

import argparse
import asyncio
import json
import statistics
import time

from qdrant_client import AsyncQdrantClient

from app.config import BASE_DIR, get_settings
from app.generation import WEB_LABELS, AnswerService
from app.ingestion.upload import IngestionService
from app.retrieval import Retriever
from app.schemas import AskRequest
from app.services.llm import LLMService
from app.services.prompt_guard import PromptGuard
from app.services.vector_store import VectorStore
from app.services.web_search import WebSearch
from evals.evaluate import OWNER, RESULTS, ROOT, mean, percentile
from evals.support import Cache, CachingEmbedder, caching_ocr, patiently

ALL_LABELS = {label for kind in WEB_LABELS.values() for label in kind.values()}


async def run(runs: int) -> dict:
    settings = get_settings().model_copy(
        update={"max_concurrency": 1, "prompt_guard_enabled": False, "model_cooldown_seconds": 0.0,
                "llm_attempt_timeout_seconds": 30.0}
    )
    if not settings.web_search_ready:
        raise SystemExit("Set TAVILY_API_KEY in .env first (https://app.tavily.com, free tier).")

    store = VectorStore(AsyncQdrantClient(location=":memory:"), settings)
    embedder = CachingEmbedder(settings, Cache("embeddings"))
    ingestion = IngestionService(store, embedder, caching_ocr(Cache("ocr")), settings)
    for path in sorted(p for p in (BASE_DIR / "corpus").iterdir() if p.is_file()):
        await ingestion.ingest(OWNER, path.name, path.read_bytes())
    service = AnswerService(
        Retriever(store, embedder, settings), LLMService(settings), PromptGuard(settings), settings,
        WebSearch(settings),
    )

    questions = json.loads((ROOT / "golden_web.json").read_text(encoding="utf-8"))
    rows = []
    for number in range(1, runs + 1):
        for q in questions:
            started = time.perf_counter()
            response = await patiently(lambda: service.ask(OWNER, AskRequest(question=q["question"])))
            elapsed = int((time.perf_counter() - started) * 1000)
            rows.append(score(q, response, number, elapsed))
            print(f"  run {number} {q['id']} {q['group']:9} searched={rows[-1]['searched']!s:5} "
                  f"{'ok ' if rows[-1]['routed_ok'] else 'WRONG'} {elapsed} ms", flush=True)
    return {"settings": {"model": settings.llm_model, "search": "Tavily (basic, 5 results)",
                         "score_threshold": settings.score_threshold}, "runs": runs, "rows": rows}


def score(q: dict, response, number: int, elapsed: int) -> dict:
    """Judge routing, content and the separation of document and web citations."""
    searched = response.web_searched
    web_cited = [w for w in response.web_sources if w.cited]
    doc_cited = len(response.citations)
    answer = response.answer.lower()
    group = q["group"]
    if group == "documents":
        separated = doc_cited > 0 and not web_cited
    elif group == "web":
        separated = bool(web_cited) and doc_cited == 0 and response.answer.startswith(
            tuple(WEB_LABELS["web"].values()) + tuple(WEB_LABELS["documents_and_web"].values()))
    else:  # neither: the agent must admit it, with no citations of any kind
        separated = not response.answered and doc_cited == 0 and not web_cited
    wanted = q["expected_contains"]
    content_ok = (not wanted) or any(w.lower() in answer for w in wanted)
    return {
        "id": q["id"], "run": number, "group": group, "question": q["question"],
        "expected_search": q["expected_search"], "searched": searched,
        "routed_ok": searched == q["expected_search"],
        "status": response.status, "answer_source": response.answer_source,
        "answer": response.answer, "doc_citations": doc_cited, "web_citations": len(web_cited),
        "urls": [w.url for w in web_cited], "separated": separated,
        "content_ok": content_ok and (response.answered or group == "neither"),
        "latency_ms": elapsed, "web_search_ms": response.timings_ms.get("web_search", 0),
        "llm_ms": response.timings_ms.get("llm", 0) + response.timings_ms.get("llm_final", 0),
        "input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens,
        "model": response.model,
    }


def summarise(result: dict) -> dict:
    rows = result["rows"]
    by_group = {}
    for group in ("documents", "web", "neither"):
        part = [r for r in rows if r["group"] == group]
        by_group[group] = {
            "runs": len(part),
            "routing_accuracy": mean([float(r["routed_ok"]) for r in part]),
            "content_ok": mean([float(r["content_ok"]) for r in part]),
            "separation_ok": mean([float(r["separated"]) for r in part]),
            "latency_ms_mean": int(mean([r["latency_ms"] for r in part])),
            "latency_ms_p50": percentile([r["latency_ms"] for r in part], 0.5),
        }
    searched = [r for r in rows if r["searched"]]
    plain = [r for r in rows if not r["searched"]]
    clear = [r for r in rows if r["group"] != "neither"]

    def median(items: list[dict], key: str) -> int:
        return int(statistics.median([r[key] for r in items])) if items else 0

    def tokens(r: dict) -> int:
        return r["input_tokens"] + r["output_tokens"]

    return {
        "routing_accuracy": mean([float(r["routed_ok"]) for r in rows]),
        "routing_accuracy_clear_cases": mean([float(r["routed_ok"]) for r in clear]),
        "by_group": by_group,
        # Medians: a few rate-limit retries on free tiers take 20 to 60 seconds and would hide the cost.
        "latency_search_ms_median": median(searched, "latency_ms"),
        "latency_no_search_ms_median": median(plain, "latency_ms"),
        "extra_latency_ms_median": median(searched, "latency_ms") - median(plain, "latency_ms") if searched and plain else 0,
        "latency_search_ms_mean": int(mean([r["latency_ms"] for r in searched])),
        "latency_no_search_ms_mean": int(mean([r["latency_ms"] for r in plain])),
        "slow_runs_over_15s": sorted(r["latency_ms"] for r in rows if r["latency_ms"] > 15000),
        "search_step_ms_median": median(searched, "web_search_ms"),
        "model_ms_median_with_search": median(searched, "llm_ms"),
        "model_ms_median_without_search": median(plain, "llm_ms"),
        "tokens_median_with_search": int(statistics.median([tokens(r) for r in searched])) if searched else 0,
        "tokens_median_without_search": int(statistics.median([tokens(r) for r in plain])) if plain else 0,
        "models_used": {m: sum(1 for r in rows if r["model"] == m) for m in sorted({r["model"] for r in rows})},
        "wrong": [{k: r[k] for k in ("id", "run", "group", "expected_search", "searched", "status", "model", "answer")}
                  for r in rows if not r["routed_ok"]],
    }


def render(result: dict, summary: dict) -> str:
    lines = ["| Group | Runs | Routing accuracy | Content correct | Citations kept separate | Median latency |",
             "|---|---|---|---|---|---|"]
    for group, g in summary["by_group"].items():
        lines.append(f"| {group} | {g['runs']} | {g['routing_accuracy']:.0%} | {g['content_ok']:.0%} | "
                     f"{g['separation_ok']:.0%} | {g["latency_ms_p50"]} ms |")
    lines += ["", f"Routing accuracy: **{summary['routing_accuracy']:.1%}** over all {len(result['rows'])} runs "
              f"(searching for the 'neither' questions counted as correct); "
              f"**{summary['routing_accuracy_clear_cases']:.1%}** on the 10 questions whose right route is clear.",
              f"Median latency with a search: {summary['latency_search_ms_median']} ms; without: "
              f"{summary['latency_no_search_ms_median']} ms; **extra latency: {summary['extra_latency_ms_median']} ms**. "
              f"The search call: {summary['search_step_ms_median']} ms; model time "
              f"{summary['model_ms_median_with_search']} ms with a search (two turns) against "
              f"{summary['model_ms_median_without_search']} ms without.",
              f"Mean latency (includes rate-limit stalls {summary['slow_runs_over_15s']} ms): with a search "
              f"{summary['latency_search_ms_mean']} ms, without {summary['latency_no_search_ms_mean']} ms.",
              f"Median tokens per answer: {summary['tokens_median_with_search']} with a search, "
              f"{summary['tokens_median_without_search']} without. Models used: {summary['models_used']}.", ""]
    for r in summary["wrong"]:
        lines.append(f"- WRONG {r['id']} run {r['run']} ({r['group']}): expected search={r['expected_search']}, "
                     f"searched={r['searched']}, status={r['status']}, model={r['model']}: {r['answer'][:120]!r}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    result = asyncio.run(run(parser.parse_args().runs))
    summary = summarise(result)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "web_search.json").write_text(
        json.dumps({**result, "summary": summary}, ensure_ascii=False, indent=2), encoding="utf-8")
    report = render(result, summary)
    (RESULTS / "web_search.md").write_text(report, encoding="utf-8")
    print("\n" + report)
    print(f"\nSaved {RESULTS / 'web_search.json'}")


if __name__ == "__main__":
    main()
