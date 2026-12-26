"""
Interactive demo: ask the agent your own questions and watch every step.
Write/DDL statements ask YOU for approval in the terminal (the database stays read-only anyway).

    python chat.py              # agent_v1
    python chat.py baseline     # compare with the single-prompt baseline
"""
import sys

import llm
from systems import SYSTEMS, new_toolbox

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def ask_human(sql):
    print(f"\n  ⚠ The assistant wants to run a WRITE statement:\n    {sql}")
    return input("  Approve? (y/N): ").strip().lower() == "y"


def main():
    system = sys.argv[1] if len(sys.argv) > 1 else "agent_reflect"
    print(f"Anatolia Market data assistant [{system}, model {llm.MODEL}] - type 'exit' to quit\n")
    while True:
        q = input("You: ").strip()
        if q.lower() in ("exit", "quit", ""):
            break
        tb = new_toolbox(approval_fn=ask_human)
        usage = llm.Usage()
        answer, trace = SYSTEMS[system](q, tb, usage)
        for t in trace:
            if "tool" in t:
                print(f"  [step {t['step']}] {t['tool']}({t['args']}) -> {t['result'][:200]}")
        print(f"\nAssistant: {answer}\n  ({usage.calls} LLM calls, {len(tb.calls)} tool calls, "
              f"{usage.prompt_tokens + usage.output_tokens} tokens)\n")


if __name__ == "__main__":
    main()
