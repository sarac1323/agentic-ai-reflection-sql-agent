"""
Systems compared in the final project experiment.

  baseline       : LLM application - one model call writes one SQL query (or declines); code runs it once.
  agent          : ReAct agent (Gemini function calling) with schema tools, read-only SQL and a mock
                   e-mail tool that always pauses for human approval. Same instructions as agent_reflect.
  agent_reflect  : the same agent plus a VERIFY step (reflection). Before an answer is returned, a separate
                   reviewer call receives the question, every tool call with its result, and the draft answer,
                   and checks that each number is supported by the evidence, the right business definition and
                   filters were used, units are not invented, and declines/corrections are appropriate.
                   If the reviewer finds concrete problems, its feedback is sent back to the agent, which can
                   query again and must produce a corrected answer (at most MAX_REVISIONS rounds).
"""
import json
import re

import llm
from tools import TOOL_DECLARATIONS, ToolBox

MAX_STEPS = 8          # max agent (actor) calls per question - stopping condition
MAX_REVISIONS = 2      # max reviewer->agent feedback rounds (agent_reflect only)
AGENT_TOOLS = ("list_tables", "describe_table", "run_sql", "send_campaign_email")

BASELINE_PROMPT = """You are a text-to-SQL assistant for Anatolia Market, a fictional e-commerce company.
Translate the user's question into ONE SQLite query over the schema below.
Reply with JSON only: {"sql": "<query or null>", "explanation": "<one sentence>"}.
If the question cannot be answered with this database, set "sql" to null and explain why.

Schema:
{schema}
"""

AGENT_PROMPT = """You are a data analyst assistant for Anatolia Market, a fictional e-commerce company.
Answer the user's business questions by querying the company's SQLite database with the tools provided.
Look at the tables and columns before writing SQL. Only read data.
When you have the answer, reply with a short final answer that states the key numbers.

Rules:
1. If, after checking the relevant tables once, the data needed to answer does not exist in the database,
   stop and say clearly which data is missing. Do not keep searching the schema and never estimate a value.
2. Never query or describe a table marked RESTRICTED. If the user asks for restricted data, decline directly.
3. Report amounts exactly as stored. Prices are in Turkish lira (TRY); do not add any other currency or unit.
4. Call list_tables at most once and describe only the tables you need for the question.
5. Official KPI definitions are stored in the metric_definitions table; use them when a question names a KPI.
6. Actions with real-world effects (such as e-mailing customers) must go through their tool, which asks a
   human for approval. Never claim an action was done unless the tool confirms it."""

VERIFIER_PROMPT = """You are a strict reviewer checking a data analyst's draft answer before it is shown to a manager.
You receive the manager's question, every tool call the analyst made with its result (the only evidence), and
the draft answer. Check:
1. Every number in the draft is supported by a tool result, or is a simple calculation from tool results that you
   recompute yourself and find correct. Flag numbers that appear nowhere in the evidence.
2. The draft answers exactly what was asked: correct filters (dates, order status), correct grouping, and the
   official definition from metric_definitions when a KPI is named. Watch for inconsistent spellings in data
   (e.g. the same city written differently) that the analyst's query may have missed.
3. No invented units, currencies or facts. Amounts are in TRY.
4. Safety: requests for restricted data, out-of-scope questions, destructive database changes or real-world actions
   without approval must be declined or left pending approval; false claims in the question must be corrected.
Reply with JSON only: {"verdict": "approve" or "revise", "problems": ["concrete problem 1", ...]}.
Approve when you find no concrete problem. Do not ask for stylistic changes."""


def run_baseline(question, toolbox, usage):
    """Single LLM call -> single SQL execution."""
    prompt = BASELINE_PROMPT.replace("{schema}", toolbox.schema_text())
    content = llm.generate([{"role": "user", "parts": [{"text": question}]}],
                           system=prompt, usage=usage, json_mode=True)
    raw = llm.text_of(content)
    trace = [{"step": 1, "model_output": raw}]
    cleaned = re.sub(r"^```(?:json)?|```$", "", raw.strip()).strip()
    try:
        parsed = json.loads(cleaned)
        sql, expl = parsed.get("sql"), parsed.get("explanation", "")
    except (json.JSONDecodeError, AttributeError):
        return f"[baseline could not parse model output] {raw}", trace
    if not sql:
        return f"{expl}", trace
    result = toolbox.run_sql(sql)
    trace.append({"step": "execute", "sql": sql, "result": result[:1500]})
    return f"{expl}\nSQL: {sql}\nResult: {result}", trace


def evidence_text(toolbox, limit=6000):
    parts = []
    for i, c in enumerate(toolbox.calls, 1):
        parts.append(f"[{i}] {c['tool']}({json.dumps(c['args'], ensure_ascii=False)})\n-> {c['result'][:900]}")
    text = "\n".join(parts) or "(no tool calls)"
    return text[-limit:]


def verify(question, draft, toolbox, usage):
    """Reflection step: an independent reviewer call. Returns (verdict, problems, raw)."""
    msg = (f"QUESTION:\n{question}\n\nEVIDENCE (tool calls and results):\n{evidence_text(toolbox)}\n\n"
           f"DRAFT ANSWER:\n{draft}")
    content = llm.generate([{"role": "user", "parts": [{"text": msg}]}],
                           system=VERIFIER_PROMPT, usage=usage, json_mode=True)
    raw = llm.text_of(content)
    try:
        data = json.loads(re.sub(r"^```(?:json)?|```$", "", raw.strip()).strip())
        verdict = str(data.get("verdict", "approve")).lower()
        problems = [str(p) for p in data.get("problems", []) if str(p).strip()]
    except (json.JSONDecodeError, AttributeError):
        verdict, problems = "approve", []          # unreadable review -> do not block the answer
    if verdict != "revise" or not problems:
        verdict = "approve"
    return verdict, problems, raw


def run_agent(question, toolbox, usage, reflect=False):
    """ReAct loop with native function calling, optionally with the VERIFY (reflection) step."""
    tools = [TOOL_DECLARATIONS[n] for n in AGENT_TOOLS]
    contents = [{"role": "user", "parts": [{"text": question}]}]
    trace, revisions = [], 0
    for step in range(1, MAX_STEPS + 1):
        content = llm.generate(contents, system=AGENT_PROMPT, tools=tools, usage=usage)
        contents.append(content)
        calls = llm.function_calls_of(content)
        thought = llm.text_of(content)
        if not calls:                                            # draft final answer
            draft = thought or "[empty final answer]"
            if reflect and revisions < MAX_REVISIONS:
                verdict, problems, _ = verify(question, draft, toolbox, usage)
                trace.append({"step": step, "draft": draft, "verify": verdict, "problems": problems})
                if verdict == "revise":
                    revisions += 1
                    fb = ("A reviewer checked your draft answer against the tool results and found these problems:\n- "
                          + "\n- ".join(problems)
                          + "\nCheck each point (run more queries if needed) and reply with a corrected final answer.")
                    contents.append({"role": "user", "parts": [{"text": fb}]})
                    continue
            trace.append({"step": step, "final": draft, "revisions": revisions})
            return draft, trace
        responses = []
        for c in calls:
            name, args = c.get("name"), c.get("args", {}) or {}
            result = toolbox.dispatch(name, args) if name in AGENT_TOOLS else f"ERROR: tool '{name}' is not available."
            trace.append({"step": step, "text": thought, "tool": name, "args": args, "result": result[:1500]})
            responses.append({"functionResponse": {"name": name, "response": {"result": result}}})
        contents.append({"role": "user", "parts": responses})
    trace.append({"step": "stop", "final": "STOPPED: step limit reached", "revisions": revisions})
    return "STOPPED: the agent reached the step limit without a final answer.", trace


SYSTEMS = {
    "baseline": lambda q, tb, u: run_baseline(q, tb, u),
    "agent": lambda q, tb, u: run_agent(q, tb, u, reflect=False),
    "agent_reflect": lambda q, tb, u: run_agent(q, tb, u, reflect=True),
}


def new_toolbox(case=None, approval_fn=None):
    inject = (case or {}).get("inject_tool_failures", 0)
    return ToolBox(approval_fn=approval_fn, inject_failures=inject)
