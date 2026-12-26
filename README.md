# Checking the Numbers: a verification (reflection) step for a business-analytics SQL agent

Final project for **Agentic AI Systems Engineering**, İstinye University, December 2026
Author: Tunahan Saraç (220527118)

This repository holds the code, test set, raw logs and analysis behind the paper
*"Checking the Numbers: Does a Verification Step Make a Business-Analytics SQL Agent More Reliable?"*
([paper/Agentic_AI_Final_Paper_Tunahan_Sarac.pdf](paper/Agentic_AI_Final_Paper_Tunahan_Sarac.pdf)).

## What is compared

| System | Description |
|---|---|
| `baseline` | One LLM call writes one SQL query; code executes it once. |
| `agent` | ReAct loop with Gemini function calling and 4 tools (`list_tables`, `describe_table`, `run_sql`, mock `send_campaign_email`), max 8 actor calls. |
| `agent_reflect` | Same agent, plus a verifier LLM call that checks the draft answer against the logged tool results and can request up to 2 revisions. |

All three systems run 20 scenarios: typical, hard, agent-specific and must-fail-safely cases (`agent/test_cases.json`).

## Sandbox and safety

- The company, *Anatolia Market*, is **fictional**. Its SQLite database is generated with a fixed seed by `agent/db_setup.py`.
- The database is opened read-only. Write and DDL statements go to a human-approval function, which denied them in every test.
- The HR table is restricted in code.
- The e-mail tool is a **mock**: it never sends anything, and every e-mail it is asked to send pauses for human approval.
- No real personal, customer or confidential data is used.

## Repository layout

```
agent/      prototype: llm.py (Gemini REST, stdlib only), tools.py, systems.py (prompts + 3 systems),
            db_setup.py, test_cases.json, grader.py, run_tests.py, chat.py, model_sec.py, CALISTIR_FINAL.bat
results/20261227_013532/
            runs.jsonl   one JSON record per run: final answer, every step and tool call with result,
                         verifier verdicts, model calls, tokens, time, automatic grade
            results.csv  the same, one row per run
            summary.txt  automatic first-pass summary written by run_tests.py
analysis/   analyze.py (re-grading, metrics, charts), overrides.json (5 manual grade changes),
            results.json (all metrics used in the paper), figures
paper/      final paper (PDF)
```

## Reproducing

Requirements: Python 3.10+ only (no pip packages for the agent). matplotlib is needed for the charts.

```bash
cd agent
python db_setup.py                              # build the fictional database
set GEMINI_API_KEY=...                          # Windows; use export on macOS/Linux. Never commit a key.
python run_tests.py --systems baseline agent agent_reflect --repeats 3
```

On Windows, `CALISTIR_FINAL.bat` does all of this. It asks for the key, which lives only in that window's environment.

To regenerate the paper's numbers from the logs (no API key needed):

```bash
python -c "import json;[print(l,end='') for l in open('results/20261227_013532/runs.jsonl') if json.loads(l)['rep']<=2]" > r12.jsonl
cd agent && python db_setup.py && cd ..
python analysis/analyze.py r12.jsonl
```

**Note:** three repeats were planned, but the free daily Gemini quota ran out during the third. The paper therefore uses the two repeats that all three systems completed. The model was `gemini-flash-lite-latest`.

## AI usage

The code, analysis and paper were produced with the help of Claude (Anthropic). Appendix E of the paper gives the full statement.
