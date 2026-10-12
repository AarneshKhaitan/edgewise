# Wave 4 G5a evidence — bounded structured-output spike (criterion A-10)

Run 12 Oct 2026 19:34–19:35 UTC (13 Oct 03:34 SGT) from `feat/wave4-explanation-pipeline`, after D5
(explanation model, Groq free tier) and B20 were approved on 13 Oct 2026 (reported by Aarnesh; see
`docs/quality/DECISIONS.md`). Command:

```
python -m app.explain.g5a --execute --episode 1:1 --episode 2:1 --report <outside the repository>
```

Report (figures only): [`wave4-g5a-report-20261012T193430Z.json`](wave4-g5a-report-20261012T193430Z.json).

| Check | Result |
| --- | --- |
| Provider and model | Groq, `openai/gpt-oss-120b`, OpenAI-compatible API, strict JSON Schema, no tools in either request |
| Calls | **2** of a 12-call cap, paced 65 s apart; both HTTP 200, `finish_reason` `stop` |
| Outcomes | both attempts `ok`; both jobs `done`; both explanations `stale_pricing`, confidence 0.90, one citation each |
| Validation | each citation is an item of that job's bound snapshot, available before its cutoff |
| Usage | 700 input / 674 and 702 output tokens (588 and 578 reasoning, a subset of output) |
| Accounting | reserved 0.2876 notional cents per attempt; provider figures 0.0509 and 0.0526; both settlements `settled`; ledgers back to reserved 0, spent 0.1035 of 1000, `fault_state` none |
| Price | notional, Groq's published rate 15/60 cents per MTok (console.groq.com model page, read 13 Oct 2026); the free tier is unbilled |
| Provenance on real bytes | 2 request packets, 2 response artifacts and 3 evidence bodies re-read from the content-addressed store; each re-hashes to its database key and matches its recorded length |

**What this proves, and what it does not.** It proves the provider boundary, the strict schema, the
deterministic citation checks, the reservation-and-settlement accounting and byte retention against
the real model. The two cases and their evidence are **synthetic development fixtures**
(`g5a-dev-fixtures-v1`, marked not held out); the classifications describe that synthetic evidence,
not any market. It is **not** a live explanation demo, and it claims no accuracy or calibration
(B7, B8). Explaining real discrepancies needs the explanation worker and first-party evidence, which
are MR-D scope.

No credential, response body or evidence text is in this repository; the retained bytes are in a
local store outside it.
