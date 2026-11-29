# Evaluation results

Generated 2026-11-29 13:53 UTC.

## Retrieval: english questions

| Config | hit@1 | hit@3 | hit@5 | recall@1 | recall@3 | recall@5 | mrr | Chunks | Context chars |
|---|---|---|---|---|---|---|---|---|---|
| A_150_dense | 0.941 | 1.0 | 1.0 | 0.843 | 1.0 | 1.0 | 0.966 | 41 | 1816 |
| B_500_dense | 0.912 | 1.0 | 1.0 | 0.814 | 0.985 | 1.0 | 0.956 | 29 | 3297 |
| C_800_dense | 0.912 | 1.0 | 1.0 | 0.814 | 0.985 | 1.0 | 0.956 | 28 | 3435 |
| D_150_hybrid | 0.971 | 1.0 | 1.0 | 0.873 | 0.971 | 0.99 | 0.985 | 41 | 1918 |
| E_500_hybrid | 0.971 | 1.0 | 1.0 | 0.873 | 0.99 | 0.99 | 0.98 | 29 | 4423 |

## Retrieval: multilingual questions

| Config | hit@1 | hit@3 | hit@5 | recall@1 | recall@3 | recall@5 | mrr | Chunks | Context chars |
|---|---|---|---|---|---|---|---|---|---|
| A_150_dense | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 41 | 1816 |
| B_500_dense | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 29 | 3297 |
| C_800_dense | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 28 | 3435 |
| D_150_hybrid | 0.833 | 1.0 | 1.0 | 0.833 | 1.0 | 1.0 | 0.889 | 41 | 1918 |
| E_500_hybrid | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 29 | 4423 |

## Similarity scores of the top chunk

| Questions | Min | Median | Max |
|---|---|---|---|
| answerable | 0.619 | 0.7237 | 0.842 |
| unanswerable | 0.5427 | 0.6655 | 0.7572 |

## Answers: english questions

| Config | faithfulness | correctness | citation_precision | false_refusal_rate | abstention_accuracy |
|---|---|---|---|---|---|
| B_500_dense | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 |
| A_150_dense | 1.0 | 0.956 | 1.0 | 0.029 | 1.0 |

## Answers: multilingual questions

| Config | faithfulness | correctness | citation_precision | false_refusal_rate | abstention_accuracy |
|---|---|---|---|---|---|
| B_500_dense | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 |
| A_150_dense | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 |

## Latency and tokens

| Config | llm_ms_p50 | llm_ms_p95 | avg_input_tokens | avg_output_tokens |
|---|---|---|---|---|
| B_500_dense | 796 | 1088 | 1256 | 44 |
| A_150_dense | 737 | 1169 | 920 | 51 |

## Judge reliability

- Known-answer cases: 10; correctness agreement 1.0, faithfulness agreement 1.0.
- Human review: 10 answers labelled, agreement 1.0.

## Selected configuration

**B_500_dense**

## Failures of the selected configuration

None.

## Answer model availability (10 s limit)

| Model | Successes | Attempts | Median ms |
|---|---|---|---|
| gemini-3.8-flash | 0 | 5 | None |
| gemini-3.5-flash-lite | 5 | 5 | 616 |
| openai/gpt-oss-20b | 5 | 5 | 587 |
