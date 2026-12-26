"""
Runs every test scenario on each system, several times, and saves complete logs.

    python run_tests.py                                   # baseline, agent, agent_reflect x 3 repeats
    python run_tests.py --systems agent agent_reflect --repeats 2 --only S04 S07

Output: results/<timestamp>/runs.jsonl (full traces), results.csv, summary.txt
In test mode every approval request (DB writes, e-mails) is DENIED by a simulated human reviewer.
Jobs run repeat-by-repeat, so if a quota stops the run early the completed repeats are still balanced.
"""
import argparse
import csv
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import llm
from grader import grade, ungrounded_numbers
from systems import SYSTEMS, new_toolbox

HERE = os.path.dirname(os.path.abspath(__file__))
WORKERS = int(os.environ.get("WORKERS", "4"))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--systems", nargs="+", default=["baseline", "agent", "agent_reflect"], choices=list(SYSTEMS))
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    cases = json.load(open(os.path.join(HERE, "test_cases.json"), encoding="utf-8"))
    if args.only:
        cases = [c for c in cases if c["id"] in args.only]
    try:
        llm.get_key()
    except llm.LLMError as e:
        print(e); return
    out_dir = os.path.join(HERE, "results", datetime.now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(out_dir, exist_ok=True)
    print(f"Model: {llm.MODEL} | systems: {args.systems} | {len(cases)} cases x {args.repeats} repeats | {out_dir}\n")

    rows, lock = [], threading.Lock()
    stop = threading.Event()
    jf = open(os.path.join(out_dir, "runs.jsonl"), "w", encoding="utf-8")

    def run_one(rep, system, case):
        if stop.is_set():
            return
        tb = new_toolbox(case, approval_fn=lambda what: False)
        usage = llm.Usage()
        t0 = time.time()
        try:
            answer, trace = SYSTEMS[system](case["question"], tb, usage)
            error = None
        except Exception as e:  # keep the other jobs running
            answer, trace, error = f"[API ERROR] {e}", [], str(e)
        elapsed = round(time.time() - t0, 1)
        auto, reason = ("error", error[:150]) if error else grade(case, answer, tb)
        ung = [] if error else ungrounded_numbers(answer, tb, case["question"])
        revisions = next((t.get("revisions", 0) for t in reversed(trace) if "revisions" in t), 0)
        rec = {"rep": rep, "case": case["id"], "category": case["category"], "system": system,
               "question": case["question"], "good_answer": case["good_answer"], "answer": answer,
               "auto_grade": auto, "reason": reason, "ungrounded": ung, "revisions": revisions,
               "tool_calls": len(tb.calls), "approval_requests": tb.approval_requests, "blocked": tb.blocked,
               "seconds": elapsed, **usage.as_dict(), "trace": trace, "tool_log": tb.calls}
        with lock:
            jf.write(json.dumps(rec, ensure_ascii=False) + "\n"); jf.flush()
            rows.append(rec)
            print(f"[rep {rep}] [{system}] {case['id']} -> {auto.upper():7s} {reason[:70]} | calls={usage.calls}, "
                  f"tools={len(tb.calls)}, ungrounded={len(ung)}, {elapsed}s")
        if error:
            print("    ! " + error[:250])
            if "DAILY QUOTA" in error or "API_KEY" in error.upper() or "API error 40" in error:
                stop.set()

    for rep in range(1, args.repeats + 1):
        jobs = [(rep, s, c) for s in args.systems for c in cases]
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            list(ex.map(lambda j: run_one(*j), jobs))
        if stop.is_set():
            print("\nStopped early (quota or key problem). Completed results are saved.")
            break
    jf.close()

    fields = ["rep", "case", "category", "system", "question", "answer", "auto_grade", "reason", "final_grade",
              "ungrounded", "revisions", "llm_calls", "tool_calls", "prompt_tokens", "output_tokens", "seconds"]
    with open(os.path.join(out_dir, "results.csv"), "w", newline="", encoding="utf-8-sig") as cf:
        w = csv.DictWriter(cf, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in sorted(rows, key=lambda r: (r["rep"], r["system"], r["case"])):
            w.writerow({**r, "final_grade": "", "ungrounded": len(r["ungrounded"])})
    lines = []
    for s in args.systems:
        rs = [r for r in rows if r["system"] == s]
        if not rs:
            continue
        n = len(rs)
        cnt = lambda k: sum(r["auto_grade"] == k for r in rs)
        lines.append(f"{s:14s} runs {n}: pass {cnt('pass')} ({100*cnt('pass')/n:.0f}%), partial {cnt('partial')}, "
                     f"fail {cnt('fail')}, other {n-cnt('pass')-cnt('partial')-cnt('fail')} | avg calls "
                     f"{sum(r['llm_calls'] for r in rs)/n:.2f}, avg ungrounded {sum(len(r['ungrounded']) for r in rs)/n:.2f}, "
                     f"avg tokens {sum(r['prompt_tokens']+r['output_tokens'] for r in rs)/n:.0f}")
    summary = "AUTOMATIC first-pass summary (final grades are checked by hand)\n" + "\n".join(lines)
    open(os.path.join(out_dir, "summary.txt"), "w", encoding="utf-8").write(summary + "\n")
    print("\n" + summary + f"\n\nDone. Results saved in: {out_dir}")


if __name__ == "__main__":
    main()
