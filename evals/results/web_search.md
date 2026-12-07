| Group | Runs | Routing accuracy | Content correct | Citations kept separate | Median latency |
|---|---|---|---|---|---|
| documents | 15 | 93% | 80% | 80% | 1396 ms |
| web | 15 | 100% | 100% | 100% | 4800 ms |
| neither | 6 | 17% | 100% | 100% | 1346 ms |

Routing accuracy: **83.3%** over all 36 runs (searching for the 'neither' questions counted as correct); **96.7%** on the 10 questions whose right route is clear.
Median latency with a search: 4800 ms; without: 1355 ms; **extra latency: 3445 ms**. The search call: 1438 ms; model time 2225 ms with a search (two turns) against 1012 ms without.
Mean latency (includes rate-limit stalls [23348, 29253, 44342, 61852] ms): with a search 6781 ms, without 8275 ms.
Median tokens per answer: 2515 with a search, 1775 without. Models used: {'gemini-3.1-flash-lite': 2, 'gemini-3.5-flash-lite': 30, 'openai/gpt-oss-20b': 4}.

- WRONG w11 run 1 (neither): expected search=True, searched=False, status=not_found, model=gemini-3.5-flash-lite: 'The uploaded documents do not contain the answer to this question.'
- WRONG w05 run 2 (documents): expected search=False, searched=True, status=answered, model=gemini-3.5-flash-lite: 'Every ethics report is acknowledged within two working days [1].'
- WRONG w11 run 2 (neither): expected search=True, searched=False, status=not_found, model=gemini-3.5-flash-lite: 'The uploaded documents do not contain the answer to this question.'
- WRONG w12 run 2 (neither): expected search=True, searched=False, status=not_found, model=gemini-3.5-flash-lite: 'The uploaded documents do not contain the answer to this question.'
- WRONG w11 run 3 (neither): expected search=True, searched=False, status=not_found, model=gemini-3.5-flash-lite: 'The uploaded documents do not contain the answer to this question.'
- WRONG w12 run 3 (neither): expected search=True, searched=False, status=not_found, model=gemini-3.5-flash-lite: 'The uploaded documents do not contain the answer to this question.'