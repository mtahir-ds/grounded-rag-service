"""Run the whole evaluation with one command and save the results.

    python -m evals.evaluate                  # retrieval, answers, judge, report
    python -m evals.evaluate --retrieval-only
    python -m evals.evaluate --fresh          # ignore cached API responses

Retrieval is measured for every configuration against evidence quotes, so the
labels stay valid whatever the chunk size. Answers are generated and judged for
the baseline and the best alternative. An in-memory Qdrant keeps runs isolated.
"""

import argparse
import asyncio
import csv
import json
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path

from qdrant_client import AsyncQdrantClient

from app.config import BASE_DIR, Settings, get_settings
from app.errors import AppError
from app.generation import SYSTEM_PROMPT, AnswerService, build_prompt
from app.ingestion.upload import IngestionService
from app.retrieval import Retriever
from app.schemas import AskRequest, RetrievedChunk
from app.services.llm import LLMService
from app.services.prompt_guard import PromptGuard
from app.services.vector_store import VectorStore
from evals.support import Cache, CachingEmbedder, Judge, caching_ocr, patiently

ROOT = Path(__file__).parent
RESULTS = ROOT / "results"
OWNER = "eval"
TOP_K = 5
BASELINE = "B_500_dense"
# The originally planned answer model, the production model and the Groq fallback.
PROBE_MODELS = ("gemini-3.8-flash", "gemini-3.5-flash-lite", "openai/gpt-oss-20b")
CONFIGS = {
    "A_150_dense": (150, 30, "dense"),
    "B_500_dense": (500, 80, "dense"),
    "C_800_dense": (800, 100, "dense"),
    "D_150_hybrid": (150, 30, "hybrid"),
    "E_500_hybrid": (500, 80, "hybrid"),
}


def normalize(text: str) -> str:
    return " ".join(text.lower().split())


def matches(item: RetrievedChunk, evidence: dict) -> bool:
    """A chunk is relevant when it comes from the labelled place and holds the quote."""
    chunk = item.chunk
    return (
        chunk.file_name == evidence["file"]
        and evidence.get("page") in (None, chunk.page)
        and normalize(evidence["quote"]) in normalize(chunk.text)
    )


def mean(values: list[float]) -> float:
    return round(statistics.fmean(values), 3) if values else 0.0


def percentile(values: list[float], fraction: float) -> int:
    ordered = sorted(values)
    return int(ordered[min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))]) if ordered else 0


def retrieval_metrics(rows: list[dict]) -> dict:
    """Hit rate, recall and MRR over answerable questions."""
    scored = [r for r in rows if r["evidence_ranks"]]
    metrics = {}
    for k in (1, 3, 5):
        found = [[rank is not None and rank <= k for rank in r["evidence_ranks"]] for r in scored]
        metrics[f"hit@{k}"] = mean([float(any(f)) for f in found])
        metrics[f"recall@{k}"] = mean([sum(f) / len(f) for f in found])
    first = [min((x for x in r["evidence_ranks"] if x), default=None) for r in scored]
    metrics["mrr"] = mean([1 / rank if rank else 0.0 for rank in first])
    return metrics


class Evaluator:
    def __init__(self, fresh: bool) -> None:
        self.base = get_settings().model_copy(
            update={
                "score_threshold": 0.0,
                "max_concurrency": 1,
                "prompt_guard_enabled": False,
                "model_cooldown_seconds": 0.0,
                "llm_attempt_timeout_seconds": 30.0,
            }
        )
        self.embeddings = Cache("embeddings", fresh)
        self.ocr = Cache("ocr", fresh)
        self.answers = Cache("answers", fresh)
        self.judge = Judge(self.base, Cache("judge", fresh))
        self.probe_cache = Cache("probe", fresh)
        self.questions = json.loads((ROOT / "golden_dataset.json").read_text(encoding="utf-8"))

    def settings_for(self, name: str) -> Settings:
        size, overlap, mode = CONFIGS[name]
        return self.base.model_copy(
            update={"chunk_size_tokens": size, "chunk_overlap_tokens": overlap, "retrieval_mode": mode}
        )

    async def retrieve(self, name: str) -> dict:
        """Ingest the corpus under one configuration and run every question."""
        settings = self.settings_for(name)
        store = VectorStore(AsyncQdrantClient(location=":memory:"), settings)
        embedder = CachingEmbedder(settings, self.embeddings)
        ingestion = IngestionService(store, embedder, caching_ocr(self.ocr), settings)
        files = sorted(p for p in (BASE_DIR / "corpus").iterdir() if p.is_file())
        chunk_total = 0
        for path in files:
            chunk_total += (await ingestion.ingest(OWNER, path.name, path.read_bytes())).chunk_count

        # Every labelled quote should exist in some chunk; otherwise the label is wrong
        # or the configuration split the evidence apart.
        points, _ = await store.client.scroll(
            settings.chunks_collection, limit=10_000, with_payload=True)
        indexed = [RetrievedChunk(chunk=p.payload, score=0.0) for p in points]
        unmatched = [
            f"{q['id']}: {e['quote']}"
            for q in self.questions for e in q["evidence"]
            if not any(matches(c, e) for c in indexed)
        ]
        if unmatched:
            print("    evidence not found in any chunk:", unmatched, flush=True)

        retriever = Retriever(store, embedder, settings)
        rows = []
        for q in self.questions:
            chunks = await retriever.retrieve(OWNER, q["question"], TOP_K)
            ranks = [
                next((i for i, c in enumerate(chunks, start=1) if matches(c, e)), None)
                for e in q["evidence"]
            ]
            rows.append(
                {
                    "id": q["id"],
                    "evidence_ranks": ranks,
                    "top_score": round(max((c.score for c in chunks), default=0.0), 4),
                    "context_chars": sum(len(c.chunk.text) for c in chunks),
                    "chunks": chunks,
                }
            )
        english = [r for r in rows if r["id"].startswith("q")]
        multilingual = [r for r in rows if r["id"].startswith("m")]
        return {
            "rows": rows,
            "retriever": retriever,
            "settings": settings,
            "summary": {
                "chunks_in_index": chunk_total,
                "unmatched_evidence": unmatched,
                "avg_context_chars": int(mean([r["context_chars"] for r in rows])),
                "english": retrieval_metrics(english),
                "multilingual": retrieval_metrics(multilingual),
            },
        }

    async def answer(self, name: str, run: dict) -> dict:
        """Generate and judge an answer for every question under one configuration."""
        settings = run["settings"]
        service = AnswerService(
            run["retriever"], LLMService(settings), PromptGuard(settings), settings
        )
        rows = []
        for q, found in zip(self.questions, run["rows"], strict=True):
            prompt = build_prompt(q["question"], found["chunks"])
            key = Cache.key(settings.llm_model, SYSTEM_PROMPT, prompt)
            if self.answers.get(key) is None:
                request = AskRequest(question=q["question"], top_k=TOP_K)
                try:
                    response = await patiently(lambda: service.ask(OWNER, request))
                    self.answers.put(key, response.model_dump())
                except AppError as error:
                    if error.status_code != 400:
                        raise
                    self.answers.put(key, {"answered": False, "answer": error.message,
                                           "status": error.code, "citations": [], "timings_ms": {}})
            response = self.answers.get(key)
            answerable = bool(q["evidence"])
            row = {
                "id": q["id"], "category": q["category"], "language": q["language"],
                "question": q["question"], "reference": q["reference"],
                "answer": response["answer"], "status": response["status"],
                "answered": response["answered"], "answerable": answerable,
                "model": response.get("model"),
                "llm_ms": response["timings_ms"].get("llm"),
                "input_tokens": response.get("usage", {}).get("input_tokens", 0),
                "output_tokens": response.get("usage", {}).get("output_tokens", 0),
                "faithfulness": None, "correctness": None, "citation_precision": None,
                "judge_reason": "",
            }
            if answerable and response["answered"]:
                context = "\n---\n".join(c.chunk.text for c in found["chunks"])
                grade = await self.judge.grade(
                    q["question"], context, q["reference"], response["answer"])
                row.update(faithfulness=grade["faithfulness"], correctness=grade["correctness"],
                           judge_reason=grade["reason"])
                # Share of cited chunks that contain labelled evidence.
                cited = [found["chunks"][c["marker"] - 1] for c in response["citations"]]
                row["citation_precision"] = mean(
                    [float(any(matches(c, e) for e in q["evidence"])) for c in cited]
                )
            elif answerable:
                row["correctness"] = 0.0
            else:
                row["correctness"] = float(not response["answered"])
            rows.append(row)
            print(f"    {name} {q['id']}: {row['status']} correctness={row['correctness']}", flush=True)
        return {"rows": rows, "summary": self.answer_summary(rows)}

    @staticmethod
    def answer_summary(rows: list[dict]) -> dict:
        def summarise(group: list[dict]) -> dict:
            answerable = [r for r in group if r["answerable"]]
            unanswerable = [r for r in group if not r["answerable"]]
            return {
                "faithfulness": mean([r["faithfulness"] for r in answerable if r["faithfulness"] is not None]),
                "correctness": mean([r["correctness"] for r in answerable]),
                "citation_precision": mean(
                    [r["citation_precision"] for r in answerable if r["citation_precision"] is not None]),
                "false_refusal_rate": mean([float(not r["answered"]) for r in answerable]),
                "abstention_accuracy": mean([r["correctness"] for r in unanswerable]),
            }

        latency = [r["llm_ms"] for r in rows if r["llm_ms"]]
        return {
            "english": summarise([r for r in rows if r["language"] == "en"]),
            "multilingual": summarise([r for r in rows if r["language"] != "en"]),
            "llm_ms_p50": percentile(latency, 0.5),
            "llm_ms_p95": percentile(latency, 0.95),
            "avg_input_tokens": int(mean([r["input_tokens"] for r in rows])),
            "avg_output_tokens": int(mean([r["output_tokens"] for r in rows])),
        }

    async def calibrate_judge(self) -> dict:
        """Check the judge against hand-labelled cases, including deliberately wrong answers."""
        cases = json.loads((ROOT / "judge_calibration.json").read_text(encoding="utf-8"))
        correct, faithful, disagreements = 0, 0, []
        for number, case in enumerate(cases, start=1):
            grade = await self.judge.grade(
                case["question"], case["context"], case["reference"], case["answer"])
            right = abs(grade["correctness"] - case["correctness"]) < 0.25
            grounded = (grade["faithfulness"] >= 0.75) == case["supported"]
            correct += right
            faithful += grounded
            if not (right and grounded):
                disagreements.append({"case": number, "expected": case["correctness"], **grade})
        return {
            "cases": len(cases),
            "correctness_agreement": round(correct / len(cases), 3),
            "faithfulness_agreement": round(faithful / len(cases), 3),
            "disagreements": disagreements,
        }

    async def probe_models(self, attempts: int = 5) -> dict:
        """Measure availability and latency of the candidate answer models (10 s limit)."""
        results = {}
        settings = get_settings()
        for model in PROBE_MODELS:
            if self.probe_cache.get(model) is None:
                service = LLMService(settings)
                provider = service._gemini if model.startswith("gemini") else service._groq
                times = []
                for _ in range(attempts):
                    started = time.perf_counter()
                    try:
                        await asyncio.wait_for(
                            provider(model, 'Reply with JSON {"ok": true}.', "ping"), 10)
                        times.append((time.perf_counter() - started) * 1000)
                    except Exception as error:  # availability is what is being measured
                        print(f"    probe {model}: {type(error).__name__}", flush=True)
                    await asyncio.sleep(2)
                self.probe_cache.put(model, {
                    "attempts": attempts, "successes": len(times),
                    "median_ms": percentile(times, 0.5) if times else None})
            results[model] = self.probe_cache.get(model)
        return results


def human_review(rows: list[dict]) -> dict:
    """Export a sample for manual grading, or compare existing manual grades with the judge."""
    path = RESULTS / "human_review.csv"
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as handle:
            labelled = [r for r in csv.DictReader(handle) if r["human_correctness"].strip()]
        if labelled:
            agree = [abs(float(r["human_correctness"]) - float(r["judge_correctness"])) < 0.25
                     for r in labelled]
            return {"labelled": len(labelled), "agreement": mean([float(a) for a in agree])}
    judged = [r for r in rows if r["faithfulness"] is not None]
    sample = judged[:: max(1, len(judged) // 10)][:10]
    fields = ["id", "question", "reference", "answer", "judge_correctness", "human_correctness"]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for r in sample:
            writer.writerow({"id": r["id"], "question": r["question"], "reference": r["reference"],
                             "answer": r["answer"], "judge_correctness": r["correctness"],
                             "human_correctness": ""})
    return {"labelled": 0, "agreement": None}


def table(header: list[str], rows: list[list[object]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def render(report: dict) -> str:
    """Build the Markdown report."""
    keys = ["hit@1", "hit@3", "hit@5", "recall@1", "recall@3", "recall@5", "mrr"]
    parts = [f"# Evaluation results\n\nGenerated {report['generated']}."]
    for group in ("english", "multilingual"):
        parts.append(f"## Retrieval: {group} questions\n\n" + table(
            ["Config", *keys, "Chunks", "Context chars"],
            [[n, *[s[group][k] for k in keys], s["chunks_in_index"], s["avg_context_chars"]]
             for n, s in report["retrieval"].items()]))
    scores = report["score_distribution"]
    parts.append("## Similarity scores of the top chunk\n\n" + table(
        ["Questions", "Min", "Median", "Max"], [[n, *v] for n, v in scores.items()]))
    if report.get("answers"):
        names = ["faithfulness", "correctness", "citation_precision", "false_refusal_rate",
                 "abstention_accuracy"]
        for group in ("english", "multilingual"):
            parts.append(f"## Answers: {group} questions\n\n" + table(
                ["Config", *names],
                [[n, *[a[group][k] for k in names]] for n, a in report["answers"].items()]))
        extra = ["llm_ms_p50", "llm_ms_p95", "avg_input_tokens", "avg_output_tokens"]
        parts.append("## Latency and tokens\n\n" + table(
            ["Config", *extra], [[n, *[a[k] for k in extra]] for n, a in report["answers"].items()]))
        judge = report["judge"]
        review = report["human_review"]
        parts.append(
            "## Judge reliability\n\n"
            f"- Known-answer cases: {judge['cases']}; correctness agreement "
            f"{judge['correctness_agreement']}, faithfulness agreement {judge['faithfulness_agreement']}.\n"
            f"- Human review: {review['labelled']} answers labelled, agreement {review['agreement']}.")
        parts.append(f"## Selected configuration\n\n**{report['winner']}**")
        failures = [
            [r["id"], r["category"], r["status"], r["correctness"], r["judge_reason"] or r["answer"][:90]]
            for r in report["winner_rows"] if r["correctness"] < 1
        ]
        parts.append("## Failures of the selected configuration\n\n" + (
            table(["Id", "Category", "Status", "Correctness", "Detail"], failures)
            if failures else "None."))
    parts.append("## Answer model availability (10 s limit)\n\n" + table(
        ["Model", "Successes", "Attempts", "Median ms"],
        [[m, v["successes"], v["attempts"], v["median_ms"]] for m, v in report["probe"].items()]))
    return "\n\n".join(parts) + "\n"


async def run(retrieval_only: bool, fresh: bool) -> None:
    evaluator = Evaluator(fresh)
    RESULTS.mkdir(exist_ok=True)
    runs = {}
    for name in CONFIGS:
        print(f"Retrieval: {name}", flush=True)
        runs[name] = await evaluator.retrieve(name)

    def ranking(name: str) -> tuple:
        s = runs[name]["summary"]
        m = s["english"]
        # Prefer finding all evidence early, then rank quality, then less context (cost).
        return (m["recall@3"], m["mrr"], -s["avg_context_chars"])

    baseline_rows = runs[BASELINE]["rows"]
    distribution = {}
    for label, wanted in (("answerable", True), ("unanswerable", False)):
        values = [r["top_score"] for r, q in zip(baseline_rows, evaluator.questions)
                  if bool(q["evidence"]) is wanted]
        distribution[label] = [min(values), round(statistics.median(values), 4), max(values)]

    report: dict = {
        "generated": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "retrieval": {n: r["summary"] for n, r in runs.items()},
        "score_distribution": distribution,
    }
    print("Probing answer models", flush=True)
    report["probe"] = await evaluator.probe_models()

    if not retrieval_only:
        challenger = max((n for n in CONFIGS if n != BASELINE), key=ranking)
        results = {}
        for name in (BASELINE, challenger):
            print(f"Answers: {name}", flush=True)
            results[name] = await evaluator.answer(name, runs[name])

        def quality(name: str) -> tuple:
            """Answer quality first, then citation precision, then fewer input tokens."""
            s = results[name]["summary"]
            english = s["english"]
            total = english["correctness"] + english["faithfulness"] + english["abstention_accuracy"]
            return (round(total, 2), round(english["citation_precision"], 2), -s["avg_input_tokens"])

        winner = max(results, key=quality)
        print("Checking the judge", flush=True)
        report.update(
            answers={n: r["summary"] for n, r in results.items()},
            winner=winner,
            winner_rows=results[winner]["rows"],
            judge=await evaluator.calibrate_judge(),
            human_review=human_review(results[winner]["rows"]),
        )
        with (RESULTS / "per_question.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            all_rows = [{"config": n, **row} for n, r in results.items() for row in r["rows"]]
            writer = csv.DictWriter(handle, fieldnames=list(all_rows[0]))
            writer.writeheader()
            writer.writerows(all_rows)

    (RESULTS / "results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    (RESULTS / "report.md").write_text(render(report), encoding="utf-8")
    print("Saved to", RESULTS)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--fresh", action="store_true", help="ignore cached API responses")
    args = parser.parse_args()
    asyncio.run(run(args.retrieval_only, args.fresh))


if __name__ == "__main__":
    main()
