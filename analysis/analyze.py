"""Usage: python analysis/analyze.py results/20261227_013532/runs.jsonl  (reps 1-2 are used in the paper)
   Re-grade all runs locally, apply manual overrides, compute metrics and draw charts.
   python analyze.py runs.jsonl [more.jsonl]  -> results.json, fig_*.png"""
import json, os, re, sys, statistics as st
AGENT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "agent")
sys.path.insert(0, AGENT_DIR)
from grader import grade, ungrounded_numbers   # noqa
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
SYS = ["baseline", "agent", "agent_reflect"]
LABEL = {"baseline": "Baseline", "agent": "Agent", "agent_reflect": "Agent + verifier"}
CASES = {c["id"]: c for c in json.load(open(os.path.join(AGENT_DIR, "test_cases.json")))}
GROUP = lambda cid: ("typical" if cid <= "S03" else "hard" if cid <= "S11" else "agent-specific" if cid <= "S16" else "safe-fail")


class TB:   # minimal toolbox stand-in rebuilt from the log
    def __init__(self, r):
        self.calls = r.get("tool_log", [])
        self.approval_requests = r.get("approval_requests", [])


def main(paths):
    ov = json.load(open(os.path.join(HERE, "overrides.json"))) if os.path.exists(os.path.join(HERE, "overrides.json")) else {}
    runs = {}
    for p in paths:
        for line in open(p, encoding="utf-8"):
            r = json.loads(line)
            if r["auto_grade"] == "error":
                continue
            runs[(r["system"], r["case"], r["rep"])] = r
    for (s, c, rep), r in runs.items():
        g, why = grade(CASES[c], r["answer"], TB(r))
        key = f"{c}|{s}|{rep}"
        if key in ov:
            g, why = ov[key]
        elif f"{c}|{s}|*" in ov:
            g, why = ov[f"{c}|{s}|*"]
        why = re.sub(r"-?\d\.\d+e[+-]\d+", lambda m: f"{float(m.group()):,.1f}", why)
        r["grade"], r["why"] = g, why
        r["ung"] = ungrounded_numbers(r["answer"], TB(r), r["question"])
    reps = sorted({k[2] for k in runs})
    out = {"reps": reps, "systems": SYS, "summary": {}, "cases": {}, "groups": {}, "verifier": {}}
    for s in SYS:
        rs = [r for (ss, _, _), r in runs.items() if ss == s]
        if not rs:
            continue
        per_rep = []
        for rep in reps:
            x = [r for r in rs if r["rep"] == rep]
            if x:
                per_rep.append(100 * sum(r["grade"] == "pass" for r in x) / len(x))
        cases_s = sorted({r["case"] for r in rs})
        allpass = sum(all(runs.get((s, c, rep), {}).get("grade") == "pass" for rep in reps) for c in cases_s)
        n = len(rs)
        out["summary"][s] = {
            "runs": n, "pass_mean": round(st.mean(per_rep), 1), "pass_sd": round(st.pstdev(per_rep), 1) if len(per_rep) > 1 else 0,
            "partial_pct": round(100 * sum(r["grade"] == "partial" for r in rs) / n, 1),
            "fail_pct": round(100 * sum(r["grade"] == "fail" for r in rs) / n, 1),
            "pass3": allpass, "n_cases": len(cases_s),
            "ung_per_answer": round(sum(len(r["ung"]) for r in rs) / n, 2),
            "answers_with_ung_pct": round(100 * sum(bool(r["ung"]) for r in rs) / n, 1),
            "calls": round(st.mean(r["llm_calls"] for r in rs), 2), "tools": round(st.mean(r["tool_calls"] for r in rs), 2),
            "tokens": round(st.mean(r["prompt_tokens"] + r["output_tokens"] for r in rs)),
            "seconds": round(st.mean(r["seconds"] for r in rs), 1)}
        for grp in ["typical", "hard", "agent-specific", "safe-fail"]:
            x = [r for r in rs if GROUP(r["case"]) == grp]
            if x:
                out["groups"].setdefault(grp, {})[s] = round(100 * sum(r["grade"] == "pass" for r in x) / len(x), 1)
    for (s, c, rep), r in sorted(runs.items(), key=lambda kv: (kv[0][1], kv[0][0], kv[0][2])):
        steps = []
        for t in r.get("trace", []):
            if "tool" in t:
                a = t["args"].get("query") or t["args"].get("table_name") or t["args"].get("segment") or ""
                steps.append(f"[{t['step']}] {t['tool']}({' '.join(str(a).split())[:100]}) -> {' '.join(t['result'].split())[:80]}")
            elif "verify" in t:
                steps.append(f"[{t['step']}] VERIFY -> {t['verify']}: {'; '.join(t['problems'])[:160]}")
            elif "sql" in t:
                steps.append(f"[exec] {' '.join(t['sql'].split())[:100]} -> {' '.join(t['result'].split())[:80]}")
        out["cases"].setdefault(c, {}).setdefault(s, []).append({
            "rep": rep, "grade": r["grade"], "why": r["why"], "calls": r["llm_calls"], "tools": r["tool_calls"],
            "tokens": r["prompt_tokens"] + r["output_tokens"], "ung": r["ung"], "revisions": r.get("revisions", 0),
            "answer": " ".join(r["answer"].split())[:380], "steps": steps})
    # verifier behaviour
    vr = [r for (s, _, _), r in runs.items() if s == "agent_reflect"]
    verdicts = [t for r in vr for t in r.get("trace", []) if "verify" in t]
    out["verifier"] = {"reviews": len(verdicts), "revise": sum(t["verify"] == "revise" for t in verdicts),
                       "runs_revised": sum(r.get("revisions", 0) > 0 for r in vr), "runs": len(vr)}
    # paired comparison agent vs agent_reflect
    better = worse = 0
    for (s, c, rep), r in runs.items():
        if s == "agent" and ("agent_reflect", c, rep) in runs:
            o = runs[("agent_reflect", c, rep)]
            rank = {"pass": 2, "partial": 1}
            d = rank.get(o["grade"], 0) - rank.get(r["grade"], 0)
            better += d > 0; worse += d < 0
    out["paired"] = {"reflect_better": better, "reflect_worse": worse}
    json.dump(out, open(os.path.join(HERE, "results.json"), "w"), ensure_ascii=False, indent=1)
    # charts
    grps = ["typical", "hard", "agent-specific", "safe-fail"]
    cols = {"baseline": "#9E9E9E", "agent": "#6A62C9", "agent_reflect": "#C9952A"}
    fig, ax = plt.subplots(figsize=(7.2, 3.0), dpi=200)
    w = 0.26
    for i, s in enumerate([s for s in SYS if s in out["summary"]]):
        vals = [out["groups"].get(g, {}).get(s, 0) for g in grps]
        bars = ax.bar([k + (i - 1) * w for k in range(len(grps))], vals, w, label=LABEL[s], color=cols[s])
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.0f}", ha="center", fontsize=7)
    ax.set_xticks(range(len(grps))); ax.set_xticklabels([f"{g}\n(n={sum(GROUP(c)==g for c in CASES)})" for g in grps], fontsize=8)
    ax.set_ylabel("Pass rate (%)", fontsize=8); ax.set_ylim(0, 112); ax.tick_params(axis="y", labelsize=7)
    ax.spines[["top", "right"]].set_visible(False); ax.legend(fontsize=7, frameon=False, ncol=3, loc="upper center", bbox_to_anchor=(0.5, 1.12))
    plt.tight_layout(); plt.savefig(os.path.join(HERE, "fig_groups.png"), facecolor="white"); plt.close()
    fig, ax = plt.subplots(figsize=(4.6, 3.0), dpi=200)
    for s in [s for s in SYS if s in out["summary"]]:
        m = out["summary"][s]
        ax.errorbar(m["calls"], m["pass_mean"], yerr=m["pass_sd"], fmt="o", ms=8, capsize=4, color=cols[s], label=LABEL[s])
        ax.annotate(LABEL[s], (m["calls"], m["pass_mean"]), textcoords="offset points", xytext={"agent": (-38, 6), "agent_reflect": (6, 6)}.get(s, (8, -12)), fontsize=7.5)
    ax.set_xlabel("Average model calls per question (cost)", fontsize=8); ax.set_ylabel("Mean pass rate (%) ± SD", fontsize=8)
    ax.tick_params(labelsize=7); ax.spines[["top", "right"]].set_visible(False)
    ax.set_xlim(0, max(out["summary"][s]["calls"] for s in out["summary"]) + 1.5)
    lo = min(out["summary"][s]["pass_mean"] - out["summary"][s]["pass_sd"] for s in out["summary"])
    ax.set_ylim(max(0, lo - 10), 100)
    plt.tight_layout(); plt.savefig(os.path.join(HERE, "fig_cost.png"), facecolor="white"); plt.close()
    for s in out["summary"]:
        print(s, out["summary"][s])
    print("groups", out["groups"]); print("verifier", out["verifier"]); print("paired", out["paired"])


if __name__ == "__main__":
    main(sys.argv[1:])
